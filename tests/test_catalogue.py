# SPDX-License-Identifier: GPL-3.0-only

from copy import deepcopy
from dataclasses import replace
import hashlib
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
from urllib.error import HTTPError, URLError

from nodephell.catalogue import (
    CATALOGUE, Collection, ProjectIdentity, build_catalogue, export_configuration,
    check_catalogue, identify_project, import_configuration, matching_entries,
    repository_setting, validate_catalogue,
)
from nodephell.catalogue_cli import browse, catalogue_command, suggest_cached
from nodephell.errors import NodePhellError


DEFINITION = b'[project]\nname = "demo"\nversion = "1.0"\ndependencies = ["helper==1.0"]\n[project.urls]\nRepository = "https://example.invalid/team/demo"\n'
LOCK = '''lock-version = "1.0"
created-by = "nodephell"
[[packages]]
name = "helper"
version = "1.0"
[[packages.wheels]]
name = "helper-1.0-py3-none-any.whl"
url = "https://example.invalid/helper-1.0-py3-none-any.whl"
hashes = {sha256 = "AAAAAAAA"}
'''.replace("AAAAAAAA", "a" * 64).encode()


def fixture(root: Path, *, target: str = "") -> tuple[dict, Path]:
    directory = root / "projects" / "demo" / "1.0" / "linux-x86_64"
    directory.mkdir(parents=True)
    (directory / "pyproject.toml").write_bytes(DEFINITION)
    (directory / "nodephell.lock.toml").write_bytes(LOCK)
    (directory / "README.md").write_text("Project instructions.\n")
    (directory / "configuration.toml").write_text(
        'schema-version = 1\nupstream = "https://example.invalid/team/demo"\n'
        'summary = "Example configuration"\n'
        'tested-versions = ["1.0", "1.2"]\ntested-commits = ["' + 'a' * 40 + '"]\n'
        f'target-directory = "{target}"\nplatforms = ["linux-x86_64"]\n'
    )
    return build_catalogue(root), directory


class CatalogueTests(unittest.TestCase):
    def test_build_is_deterministic_and_keeps_readme_out_of_project_files(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            data, directory = fixture(root)
            first = (root / CATALOGUE).read_bytes()
            self.assertEqual(data, build_catalogue(root))
            self.assertEqual(first, (root / CATALOGUE).read_bytes())
            entry = data["entries"][0]
            self.assertEqual(entry["id"], "demo/1.0/linux-x86_64")
            for file in entry["files"]:
                self.assertEqual(file["sha256"], hashlib.sha256((directory / file["path"]).read_bytes()).hexdigest())
            readme = next(file for file in entry["files"] if file["path"] == "README.md")
            self.assertIsNone(readme["destination"])

    def test_rejects_escaping_duplicate_and_conflicting_catalogue_paths(self):
        with tempfile.TemporaryDirectory() as temporary:
            data, _ = fixture(Path(temporary))
            for key, value in (("path", "../outside"), ("path", "/absolute"), ("destination", ".git/config"), ("destination", "a\\b"), ("destination", [])):
                changed = deepcopy(data)
                changed["entries"][0]["files"][0][key] = value
                with self.subTest(key=key, value=value), self.assertRaises(NodePhellError):
                    validate_catalogue(changed)
            changed = deepcopy(data)
            changed["entries"].append(changed["entries"][0])
            with self.assertRaises(NodePhellError):
                validate_catalogue(changed)

    def test_symlinked_collection_file_is_rejected(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            _, directory = fixture(root)
            (directory / "README.md").unlink()
            (directory / "README.md").symlink_to(root / CATALOGUE)
            with self.assertRaisesRegex(NodePhellError, "symlink"):
                build_catalogue(root)

    def test_source_setting_supports_local_and_static_https_but_rejects_credentials(self):
        with tempfile.TemporaryDirectory() as temporary:
            home = Path(temporary)
            self.assertEqual(repository_setting("https://mirror.invalid/configs/catalogue.json", home), "https://mirror.invalid/configs")
            self.assertEqual(repository_setting(user_home=home), "https://mirror.invalid/configs")
            self.assertEqual(repository_setting(str(home), home), str(home))
            for location in ("http://mirror.invalid/", "https://name:secret@mirror.invalid/", "https://mirror.invalid/?token=secret"):
                with self.subTest(location=location), self.assertRaises(NodePhellError):
                    repository_setting(location, home)

    def test_remote_cache_uses_ttl_conditional_requests_and_offline_objects(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            data, directory = fixture(root / "collection")
            collection = Collection("https://mirror.invalid/static", root / "home")
            encoded = json.dumps(data).encode()
            with patch.object(collection, "_fetch", return_value=(encoded, {"etag": '"version1"'})) as fetch:
                self.assertEqual(collection.catalogue(), data)
                self.assertEqual(collection.catalogue(), data)
                self.assertEqual(fetch.call_count, 1)
            unchanged = HTTPError("https://mirror.invalid", 304, "unchanged", {}, None)
            with patch.object(collection, "_fetch", side_effect=unchanged) as fetch:
                self.assertEqual(collection.catalogue(refresh=True), data)
                self.assertEqual(fetch.call_args.args[1], {"If-None-Match": '"version1"'})
            file = data["entries"][0]["files"][0]
            contents = (directory / file["path"]).read_bytes()
            with patch.object(collection, "_fetch", return_value=(contents, {})) as fetch:
                self.assertEqual(collection.file(data["entries"][0], file), contents)
                self.assertEqual(collection.file(data["entries"][0], file, offline=True), contents)
                self.assertEqual(fetch.call_count, 1)
            with patch.object(collection, "_fetch", side_effect=AssertionError("unexpected network")):
                self.assertEqual(collection.catalogue(offline=True), data)

    def test_remote_corruption_is_rejected_before_caching(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            data, _ = fixture(root / "collection")
            collection = Collection("https://mirror.invalid/static", root / "home")
            file = data["entries"][0]["files"][0]
            with patch.object(collection, "_fetch", return_value=(b"wrong data", {})):
                with self.assertRaisesRegex(NodePhellError, "checksum mismatch"):
                    collection.file(data["entries"][0], file)
            self.assertFalse((collection.objects / file["sha256"]).exists())
            with self.assertRaisesRegex(NodePhellError, "not cached"):
                collection.file(data["entries"][0], file, offline=True)

    def test_network_failure_uses_stale_catalogue_and_offline_without_cache_fails(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            data, _ = fixture(root / "collection")
            collection = Collection("https://mirror.invalid/static", root / "home")
            with self.assertRaisesRegex(NodePhellError, "no cached"):
                collection.catalogue(offline=True)
            with patch.object(collection, "_fetch", return_value=(json.dumps(data).encode(), {})):
                collection.catalogue()
            with patch.object(collection, "_fetch", side_effect=URLError("offline")):
                self.assertEqual(collection.catalogue(refresh=True), data)
                self.assertIn("stale", collection.status)

    def test_corrupt_cached_catalogue_and_object_are_repaired_without_stale_validators(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            data, directory = fixture(root / "collection")
            collection = Collection("https://mirror.invalid/static", root / "home")
            collection.cache.mkdir(parents=True)
            (collection.cache / CATALOGUE).write_text("broken JSON")
            (collection.cache / "http.json").write_text('{"etag": "old"}')
            with patch.object(collection, "_fetch", return_value=(json.dumps(data).encode(), {})) as fetch:
                self.assertEqual(collection.catalogue(refresh=True), data)
                self.assertEqual(fetch.call_args.args[1], {})
            file = data["entries"][0]["files"][0]
            collection.objects.mkdir(parents=True)
            (collection.objects / file["sha256"]).write_bytes(b"damaged")
            with self.assertRaisesRegex(NodePhellError, "damaged"):
                collection.file(data["entries"][0], file, offline=True)
            contents = (directory / file["path"]).read_bytes()
            with patch.object(collection, "_fetch", return_value=(contents, {})):
                self.assertEqual(collection.file(data["entries"][0], file), contents)
            self.assertEqual((collection.objects / file["sha256"]).read_bytes(), contents)

    def test_matching_does_not_infer_version_ranges_or_match_unrelated_versions(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            data, _ = fixture(root)
            identity = ProjectIdentity(root, "git@example.invalid:team/demo.git", "other", "1.1", "b" * 40)
            matches = matching_entries(data["entries"], identity)
            self.assertEqual(matches[0][1], ("same upstream",))
            identity = replace(identity, version="1.2", commit="a" * 40)
            self.assertEqual(matching_entries(data["entries"], identity)[0][1], ("same upstream", "tested commit", "tested version"))
            unrelated = ProjectIdentity(root, "https://elsewhere.invalid/other", "other", "1.0")
            self.assertEqual(matching_entries(data["entries"], unrelated)[0][1], ())
            fork = replace(unrelated, commit="a" * 40)
            self.assertIn("tested commit", matching_entries(data["entries"], fork)[0][1])
            self.assertEqual(len(matching_entries(data["entries"], identity, "demo 1.2 linux")), 1)

    def test_import_cancels_or_refuses_conflicts_without_changing_project(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            data, _ = fixture(root / "collection")
            target = root / "project"
            target.mkdir()
            (target / "pyproject.toml").write_text("original")
            collection = Collection(str(root / "collection"), root)
            with self.assertRaisesRegex(NodePhellError, "existing files differ"):
                import_configuration(collection, data["entries"][0], target, confirm=lambda: True, announce=lambda _: None, user_home=root)
            self.assertIsNone(import_configuration(collection, data["entries"][0], target, replace=True, confirm=lambda: False, announce=lambda _: None, user_home=root))
            self.assertEqual((target / "pyproject.toml").read_text(), "original")
            self.assertFalse((target / "nodephell.lock.toml").exists())

    def test_import_backup_keeps_readme_and_removes_obsolete_lock(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            data, _ = fixture(root / "collection")
            target = root / "project"
            target.mkdir()
            (target / "pyproject.toml").write_text("original")
            (target / "pylock.toml").write_text("old lock")
            (target / "README.md").write_text("upstream README")
            collection = Collection(str(root / "collection"), root)
            imported = import_configuration(collection, data["entries"][0], target, replace=True, confirm=lambda: True, announce=lambda _: None, user_home=root)
            self.assertEqual(imported, target)
            self.assertEqual((target / "pyproject.toml").read_bytes(), DEFINITION)
            self.assertFalse((target / "pylock.toml").exists())
            self.assertEqual((target / "README.md").read_text(), "upstream README")
            backup = next((target / ".nodephell/catalogue-backups").iterdir())
            self.assertEqual((backup / "pyproject.toml").read_text(), "original")
            self.assertEqual((backup / "pylock.toml").read_text(), "old lock")

    def test_new_files_need_only_import_confirmation_and_no_backups(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            data, _ = fixture(root / "collection")
            target = root / "project"
            target.mkdir()
            collection = Collection(str(root / "collection"))
            events = []
            read = collection.file
            def confirm():
                events.append("confirm")
                return True
            def retrieve(*args, **kwargs):
                self.assertEqual(events[0], "confirm")
                events.append("retrieve")
                return read(*args, **kwargs)
            with patch.object(collection, "file", side_effect=retrieve), patch("builtins.input", side_effect=AssertionError("unexpected prompt")):
                import_configuration(collection, data["entries"][0], target, confirm=confirm, confirm_backup=lambda: self.fail("no originals to back up"), announce=lambda _: None, user_home=root)
            self.assertFalse((target / ".nodephell").exists())
            self.assertEqual((target / "pyproject.toml").read_bytes(), DEFINITION)

    def test_requested_original_backups_exist_before_retrieval(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            data, _ = fixture(root / "collection")
            target = root / "project"
            target.mkdir()
            (target / "pyproject.toml").write_text("original")
            collection = Collection(str(root / "collection"))
            events = []
            read = collection.file
            def confirm():
                events.append("confirm")
                return True
            def confirm_backup():
                events.append("backup choice")
                return True
            def retrieve(*args, **kwargs):
                self.assertEqual(events[:2], ["confirm", "backup choice"])
                backup = next((target / ".nodephell/catalogue-backups").iterdir())
                self.assertEqual((backup / "pyproject.toml").read_text(), "original")
                self.assertEqual((target / "pyproject.toml").read_text(), "original")
                events.append("retrieve")
                return read(*args, **kwargs)
            with patch.object(collection, "file", side_effect=retrieve):
                import_configuration(collection, data["entries"][0], target, replace=True, confirm=confirm, confirm_backup=confirm_backup, announce=lambda _: None, user_home=root)
            self.assertEqual((target / "pyproject.toml").read_bytes(), DEFINITION)

    def test_backup_can_be_declined_and_cancellation_never_retrieves_files(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            data, _ = fixture(root / "collection")
            target = root / "project"
            target.mkdir()
            (target / "pyproject.toml").write_text("original")
            collection = Collection(str(root / "collection"))
            with patch.object(collection, "file", side_effect=AssertionError("retrieved before confirmation")):
                import_configuration(collection, data["entries"][0], target, replace=True, confirm=lambda: False, confirm_backup=lambda: self.fail("cancelled import"), announce=lambda _: None, user_home=root)
            self.assertFalse((target / ".nodephell").exists())
            import_configuration(collection, data["entries"][0], target, replace=True, confirm=lambda: True, confirm_backup=lambda: False, announce=lambda _: None, user_home=root)
            self.assertFalse((target / ".nodephell").exists())
            self.assertEqual((target / "pyproject.toml").read_bytes(), DEFINITION)

    def test_backup_failure_stops_before_retrieval_or_replacement(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            data, _ = fixture(root / "collection")
            target = root / "project"
            target.mkdir()
            (target / "pyproject.toml").write_text("original")
            collection = Collection(str(root / "collection"))
            with patch("nodephell.catalogue._atomic", side_effect=OSError("backup disk error")), patch.object(collection, "file", side_effect=AssertionError("retrieval before backup")):
                with self.assertRaises(OSError):
                    import_configuration(collection, data["entries"][0], target, replace=True, confirm=lambda: True, confirm_backup=lambda: True, announce=lambda _: None, user_home=root)
            self.assertEqual((target / "pyproject.toml").read_text(), "original")
            self.assertFalse((target / "nodephell.lock.toml").exists())

    def test_import_failure_rolls_back_already_written_files(self):
        from nodephell.catalogue import _atomic
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            data, _ = fixture(root / "collection")
            target = root / "project"
            target.mkdir()
            (target / "pyproject.toml").write_text("original")
            def write(path, contents):
                if path == target / "pyproject.toml" and contents == DEFINITION:
                    raise OSError("simulated disk error")
                _atomic(path, contents)
            with patch("nodephell.catalogue._atomic", side_effect=write):
                with self.assertRaisesRegex(NodePhellError, "restored project files"):
                    import_configuration(Collection(str(root / "collection")), data["entries"][0], target, replace=True, confirm=lambda: True, announce=lambda _: None, user_home=root)
            self.assertEqual((target / "pyproject.toml").read_text(), "original")
            self.assertFalse((target / "nodephell.lock.toml").exists())

    def test_import_rechecks_files_after_confirmation(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            data, _ = fixture(root / "collection")
            target = root / "project"
            target.mkdir()
            def confirm():
                (target / "pyproject.toml").write_text("changed in editor")
                return True
            with self.assertRaisesRegex(NodePhellError, "changed while reviewing"):
                import_configuration(Collection(str(root / "collection")), data["entries"][0], target, confirm=confirm, announce=lambda _: None, user_home=root)
            self.assertEqual((target / "pyproject.toml").read_text(), "changed in editor")
            self.assertFalse((target / "nodephell.lock.toml").exists())

    def test_import_checks_upstream_requirements_before_writing(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            _, directory = fixture(root / "collection")
            (directory / "nodephell.lock.toml").write_bytes(
                LOCK + b'\n[tool.nodephell.source]\nfingerprint = "' + b'a' * 64 + b'"\nrequirements = ["profile.txt"]\nreplace-dependencies = true\n'
            )
            (directory / "profile.txt").write_text("-r upstream.txt\nhelper==1.0\n")
            with (directory / "configuration.toml").open("a") as file:
                file.write('\n[files]\n"profile.txt" = "profile.txt"\n"nodephell.lock.toml" = "nodephell.lock.toml"\n')
            entry = build_catalogue(root / "collection")["entries"][0]
            target = root / "project"
            target.mkdir()
            collection = Collection(str(root / "collection"))
            with self.assertRaisesRegex(NodePhellError, "upstream.txt"):
                import_configuration(collection, entry, target, confirm=lambda: True, announce=lambda _: None, user_home=root)
            self.assertFalse((target / "profile.txt").exists())
            (target / "upstream.txt").write_text("helper>=1.0\n")
            import_configuration(collection, entry, target, confirm=lambda: True, announce=lambda _: None, user_home=root)
            self.assertTrue((target / "profile.txt").exists())

    def test_import_targets_checkout_subdirectory_and_supports_in_place(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            data, _ = fixture(root / "collection", target="renderer")
            target = root / "project"
            target.mkdir()
            collection = Collection(str(root / "collection"))
            with patch.object(collection, "file") as retrieve:
                with self.assertRaises(NodePhellError) as raised:
                    import_configuration(collection, data["entries"][0], target, user_home=root)
                retrieve.assert_not_called()
            self.assertIn(str(target / "renderer"), str(raised.exception))
            self.assertIn("from the directory of the project", raised.exception.guidance)
            self.assertIn("--project", raised.exception.guidance)
            self.assertIn("--in-place", raised.exception.guidance)
            self.assertFalse((target / "renderer").exists())
            (target / "renderer").mkdir()
            result = import_configuration(collection, data["entries"][0], target, confirm=lambda: True, announce=lambda _: None, user_home=root)
            self.assertEqual(result, target / "renderer")
            other = root / "installed-plugin"
            other.mkdir()
            result = import_configuration(collection, data["entries"][0], other, in_place=True, confirm=lambda: True, announce=lambda _: None, user_home=root)
            self.assertEqual(result, other)

    def test_import_rejects_symlink_destination_without_writing_other_files(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            data, _ = fixture(root / "collection")
            target = root / "project"
            target.mkdir()
            outside = root / "outside.toml"
            outside.write_text("unchanged")
            (target / "pyproject.toml").symlink_to(outside)
            with self.assertRaisesRegex(NodePhellError, "symlink"):
                import_configuration(Collection(str(root / "collection")), data["entries"][0], target, replace=True, confirm=lambda: True, announce=lambda _: None, user_home=root)
            self.assertEqual(outside.read_text(), "unchanged")
            self.assertFalse((target / "nodephell.lock.toml").exists())

    def test_support_script_is_copied_with_mode_and_never_executed(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            _, directory = fixture(root / "collection")
            (directory / "launch.sh").write_text('#!/bin/sh\necho should-not-run\n')
            (directory / "launch.sh").chmod(0o755)
            with (directory / "configuration.toml").open("a") as file:
                file.write('\n[files]\n"launch.sh" = "launch.sh"\n')
            entry = build_catalogue(root / "collection")["entries"][0]
            target = root / "project"
            target.mkdir()
            with patch("nodephell.catalogue.subprocess.run", side_effect=OSError("no Git metadata")) as run:
                import_configuration(Collection(str(root / "collection")), entry, target, confirm=lambda: True, announce=lambda _: None, user_home=root)
            self.assertTrue(all(call.args[0][0] == "git" for call in run.call_args_list))
            self.assertEqual((target / "launch.sh").stat().st_mode & 0o777, 0o755)

    def test_export_build_import_round_trip_without_downloads(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            project = root / "demo"
            project.mkdir()
            (project / "pyproject.toml").write_bytes(DEFINITION)
            (project / "nodephell.lock.toml").write_bytes(LOCK)
            directory = export_configuration(project, root / "collection", upstream="https://example.invalid/team/demo", notes="Ran the application successfully.", tested_versions=("1.0",))
            self.assertEqual(directory, root / "collection/projects/demo/1.0/linux-x86_64")
            entry = build_catalogue(root / "collection")["entries"][0]
            target = root / "other"
            target.mkdir()
            import_configuration(Collection(str(root / "collection")), entry, target, confirm=lambda: True, announce=lambda _: None, user_home=root)
            self.assertEqual((target / "nodephell.lock.toml").read_bytes(), LOCK)
            with self.assertRaisesRegex(NodePhellError, "already exists"):
                export_configuration(project, root / "collection", version="1.0")

    def test_export_rejects_personal_paths_and_has_no_redundant_validation_flag(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            project = root / "demo"
            project.mkdir()
            (project / "pyproject.toml").write_bytes(DEFINITION)
            (project / "notes.txt").write_text("/home/personal/project")
            with self.assertRaisesRegex(NodePhellError, "personal paths"):
                export_configuration(project, root / "collection", include=("notes.txt",))
            path = export_configuration(project, root / "collection")
            data = build_catalogue(root / "collection")
            self.assertNotIn("validated", data["entries"][0])
            self.assertIn("Contribute only after running the application", (path / "README.md").read_text())

    def test_export_includes_nested_requirements_and_constraints(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            project = root / "demo"
            (project / "requirements").mkdir(parents=True)
            (project / "pyproject.toml").write_bytes(DEFINITION)
            (project / "nodephell.lock.toml").write_bytes(
                LOCK + b'\n[tool.nodephell.source]\nfingerprint = "' + b'a' * 64 + b'"\nrequirements = ["profile.txt"]\nreplace-dependencies = true\n'
            )
            (project / "profile.txt").write_text("-r requirements/base.txt\n")
            (project / "requirements/base.txt").write_text("-c ../constraints.txt\nhelper>=1\n")
            (project / "constraints.txt").write_text("helper==1.0\n")
            path = export_configuration(project, root / "collection", omit_project=True)
            self.assertEqual((path / "requirements/base.txt").read_bytes(), (project / "requirements/base.txt").read_bytes())
            self.assertTrue((path / "constraints.txt").is_file())
            self.assertFalse((path / "pyproject.toml").exists())

    def test_catalogue_search_and_cli_help_do_not_resolve_or_install_packages(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            fixture(root / "collection")
            with patch("builtins.print") as say:
                self.assertEqual(catalogue_command(["search", "demo", "--repository", str(root / "collection"), "--project", str(root)]), 0)
            self.assertTrue(any("demo/1.0/linux-x86_64" in str(call) for call in say.call_args_list))
            for flags, expected_backup in (([], True), (["--no-backup"], False), (["--backup"], True)):
                with patch("nodephell.catalogue_cli.import_configuration", return_value=None) as transfer, patch("builtins.input", side_effect=AssertionError("unattended import prompted")), patch("builtins.print"):
                    catalogue_command([
                        "import", "demo/1.0/linux-x86_64", "--repository", str(root / "collection"),
                        "--project", str(root), "--yes", *flags,
                    ])
                    self.assertTrue(transfer.call_args.kwargs["confirm"]())
                    self.assertEqual(transfer.call_args.kwargs["confirm_backup"](), expected_backup)

    def test_browser_search_and_readme_view_use_existing_navigation(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            data, _ = fixture(root / "collection")
            identity = ProjectIdentity(root, name="demo")
            collection = Collection(str(root / "collection"))
            with patch("nodephell.catalogue_cli.read_browser_choice", side_effect=["/", "1", "1", "1", ""]), patch("builtins.input", side_effect=["demo", "r", ""]), patch("builtins.print") as say:
                browse(collection, matching_entries(data["entries"], identity), root, offline=True)
            self.assertTrue(any("Project instructions" in str(call) for call in say.call_args_list))
            self.assertFalse((root / "pyproject.toml").exists())

    def test_workflow_hints_use_only_cached_or_local_data(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            data, _ = fixture(root / "collection")
            collection = Collection("https://mirror.invalid/static", root / "home")
            collection.cache.mkdir(parents=True)
            (collection.cache / CATALOGUE).write_text(json.dumps(data))
            with patch("nodephell.catalogue_cli.Collection", return_value=collection), patch.object(collection, "_fetch", side_effect=AssertionError("network")), patch("nodephell.catalogue_cli.identify_project", return_value=ProjectIdentity(root, name="demo")), patch("builtins.print") as say:
                suggest_cached(root)
            self.assertTrue(any("Shared configurations may fit" in str(call) for call in say.call_args_list))

    def test_identity_uses_exact_git_tag_and_project_repository_url(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            (root / "pyproject.toml").write_bytes(DEFINITION)
            def git(directory, *arguments):
                return {
                    ("rev-parse", "--show-toplevel"): str(root),
                    ("describe", "--tags", "--exact-match"): "v2.0.0",
                    ("rev-parse", "HEAD"): "b" * 40,
                }.get(arguments, "")
            with patch("nodephell.catalogue._git", side_effect=git):
                identity = identify_project(root)
            self.assertEqual(identity.version, "2.0.0")
            self.assertEqual(identity.upstream, "https://example.invalid/team/demo")
            self.assertEqual(identity.commit, "b" * 40)

    def test_export_derives_checkout_directory_commit_and_locked_platform(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            checkout = root / "checkout"
            project = checkout / "renderer"
            project.mkdir(parents=True)
            (project / "pyproject.toml").write_bytes(DEFINITION)
            (project / "nodephell.lock.toml").write_bytes(LOCK + (
                '\n[tool.nodephell.runtime]\nimplementation = "cpython"\n'
                'version = "3.12.15"\nplatform = "aarch64-unknown-linux-gnu"\n'
                'name = "cpython.tar.gz"\nurl = "https://example.invalid/cpython.tar.gz"\n'
                '[tool.nodephell.runtime.hashes]\nsha256 = "' + 'b' * 64 + '"\n'
            ).encode())
            identity = ProjectIdentity(checkout, "git@example.invalid:team/demo.git", "demo", "2.0", "a" * 40)
            with patch("nodephell.catalogue.identify_project", return_value=identity), patch("nodephell.catalogue._git", return_value=""):
                destination = export_configuration(project, root / "collection")
            data = build_catalogue(root / "collection", strict=True)
            entry = data["entries"][0]
            self.assertEqual(entry["target-directory"], "renderer")
            self.assertEqual(entry["platforms"], ["linux-aarch64"])
            self.assertEqual(entry["tested-commits"], ["a" * 40])
            self.assertEqual(entry["tested-versions"], ["2.0"])
            self.assertEqual(entry["upstream"], "https://example.invalid/team/demo")
            descriptor = destination / "configuration.toml"
            descriptor.write_text(descriptor.read_text().replace('"linux-aarch64"', '"linux-x86_64"'))
            with self.assertRaisesRegex(NodePhellError, "conflicts with the locked runtime"):
                build_catalogue(root / "collection", strict=True)

    def test_export_reads_project_supplied_recipe_and_file_destinations(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            project = root / "demo"
            project.mkdir()
            (project / "pyproject.toml").write_bytes(DEFINITION)
            (project / "nodephell.lock.toml").write_bytes(LOCK)
            (project / "requirements-gpu.txt").write_text("helper==1.0\n")
            recipe = project / "nodephell-share.toml"
            recipe.write_text(
                'schema-version = 1\nsummary = "GPU dependencies"\nnotes = "Install GPU drivers first."\n'
                'platforms = ["linux-x86_64"]\n[collection]\nproject-name = "demo-gpu"\n'
                'configuration = "linux-x86_64-rocm64"\n[files]\n'
                '"dependency-profile.txt" = "requirements-gpu.txt"\n'
                '"nodephell.lock.toml" = "nodephell.lock.toml"\n'
            )
            exported = export_configuration(project, root / "collection")
            entry = build_catalogue(root / "collection", strict=True)["entries"][0]
            self.assertEqual(entry["summary"], "GPU dependencies")
            self.assertEqual(entry["id"], "demo-gpu/1.0/linux-x86_64-rocm64")
            self.assertEqual((exported / "dependency-profile.txt").read_text(), "helper==1.0\n")
            self.assertFalse((exported / "pyproject.toml").exists())
            self.assertTrue(any(file["destination"] == "requirements-gpu.txt" for file in entry["files"]))
            other = export_configuration(project, root / "other", metadata_file=recipe)
            self.assertEqual((other / "configuration.toml").read_bytes(), (exported / "configuration.toml").read_bytes())

    def test_publication_check_rejects_missing_metadata_and_stale_index(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            _, directory = fixture(root)
            descriptor = directory / "configuration.toml"
            with self.assertRaisesRegex(NodePhellError, "incomplete contribution metadata"):
                check_catalogue(root)
            with descriptor.open("a") as output:
                output.write('\n[files]\n"pyproject.toml" = "pyproject.toml"\n"nodephell.lock.toml" = "nodephell.lock.toml"\n')
            build_catalogue(root, strict=True)
            before = (root / CATALOGUE).read_bytes()
            check_catalogue(root)
            self.assertEqual((root / CATALOGUE).read_bytes(), before)
            (directory / "README.md").write_text("Updated instructions\n")
            with self.assertRaisesRegex(NodePhellError, "stale"):
                check_catalogue(root)
            descriptor.write_text(descriptor.read_text().replace("a" * 40, "short-commit"))
            with self.assertRaisesRegex(NodePhellError, "full Git commit IDs"):
                build_catalogue(root, strict=True)
            descriptor.unlink()
            with self.assertRaisesRegex(NodePhellError, "missing.*configuration.toml"):
                check_catalogue(root)

    def test_dirty_checkout_is_not_silently_recorded_as_tested_head(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            project = root / "demo"
            project.mkdir()
            (project / "pyproject.toml").write_bytes(DEFINITION)
            identity = ProjectIdentity(project, "https://example.invalid/team/demo", "demo", "1.0", "a" * 40)
            with patch("nodephell.catalogue.identify_project", return_value=identity), patch("nodephell.catalogue._git", return_value="modified.py"):
                destination = export_configuration(project, root / "collection")
            entry = build_catalogue(root / "collection", strict=True)["entries"][0]
            self.assertEqual(entry["tested-commits"], [])
            self.assertEqual(entry["tested-versions"], [])
            self.assertEqual(entry["source-commit"], "a" * 40)
            self.assertEqual(entry["working-tree-changes"], ["modified.py"])
            self.assertIn("tracked changes", (destination / "README.md").read_text())

    def test_export_command_updates_catalogue_without_handwritten_metadata(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            project = root / "demo"
            project.mkdir()
            (project / "pyproject.toml").write_bytes(DEFINITION)
            with patch("builtins.print"):
                self.assertEqual(catalogue_command(["export", str(root / "collection"), "--project", str(project)]), 0)
            check_catalogue(root / "collection")

    def test_export_inventory_is_offline_scoped_and_does_not_trust_approvals(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            project = root / "demo"
            project.mkdir()
            (project / "pyproject.toml").write_bytes(DEFINITION)
            lock = LOCK.replace(b'https://example.invalid/', b'https://files.pythonhosted.org/')
            (project / "nodephell.lock.toml").write_bytes(lock)
            repo = root / "collection"
            repo.mkdir()
            (repo / "source-policy.toml").write_text('not valid TOML')
            with patch('nodephell.source_review.PyPIRecords.release', side_effect=AssertionError('metadata access')), patch('nodephell.source_review.load_policy', side_effect=AssertionError('policy access')):
                destination = export_configuration(project, repo)
            report = json.loads((destination / 'contribution-review.json').read_text())
            self.assertEqual(report['report-type'], 'contributor-inventory')
            self.assertEqual(report['origin-verification'], 'not-performed')
            self.assertTrue(report['human-merge-review-required'])
            self.assertEqual(report['counts'], {'verification-pending': 1})
            self.assertEqual(report['configuration']['id'], 'demo/1.0/linux-x86_64')
            for finding in report['findings']:
                self.assertEqual(finding['configurations'], ['demo/1.0/linux-x86_64'])
            self.assertNotIn(str(root), json.dumps(report))
            self.assertIn('Prepared offline', (destination / 'contribution-review.md').read_text())

    def test_export_inventory_hashes_originals_and_is_not_imported_into_project(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            project = root / 'demo'
            project.mkdir()
            (project / 'pyproject.toml').write_bytes(DEFINITION)
            (project / 'nodephell.lock.toml').write_bytes(LOCK)
            destination = export_configuration(project, root / 'collection')
            report = json.loads((destination / 'contribution-review.json').read_text())
            self.assertEqual({file['path'] for file in report['files']}, {'pyproject.toml', 'nodephell.lock.toml', 'README.md', 'configuration.toml'})
            for file in report['files']:
                self.assertEqual(file['sha256'], hashlib.sha256((destination / file['path']).read_bytes()).hexdigest())
            self.assertEqual((destination / 'nodephell.lock.toml').read_bytes(), LOCK)
            entry = build_catalogue(root / 'collection')['entries'][0]
            self.assertFalse(any(file['path'].startswith('contribution-review.') for file in entry['files']))
            target = root / 'other'
            target.mkdir()
            import_configuration(Collection(str(root / 'collection')), entry, target, confirm=lambda: True, announce=lambda _: None, user_home=root)
            self.assertFalse((target / 'contribution-review.json').exists())

    def test_export_report_failure_does_not_leave_partial_contribution(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            project = root / 'demo'
            project.mkdir()
            (project / 'pyproject.toml').write_bytes(DEFINITION)
            with patch('nodephell.source_review.contribution_review', side_effect=NodePhellError('inventory failed')):
                with self.assertRaisesRegex(NodePhellError, 'inventory failed'):
                    export_configuration(project, root / 'collection')
            self.assertFalse((root / 'collection/projects/demo/1.0/linux-x86_64').exists())
            self.assertFalse(list((root / 'collection').rglob('.configuration-*')))
            self.assertEqual((project / 'pyproject.toml').read_bytes(), DEFINITION)

    def test_export_reserves_generated_report_names(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            (root / 'pyproject.toml').write_bytes(DEFINITION)
            for name in ['contribution-review.json', 'contribution-review.md']:
                (root / name).write_text('supplied approval')
                with self.assertRaisesRegex(NodePhellError, 'generated by export'):
                    export_configuration(root, root / 'collection', include=(name,))

    def test_export_inventory_preserves_git_commit_and_support_file_identity(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            project = root / 'demo'
            project.mkdir()
            (project / 'pyproject.toml').write_bytes(DEFINITION)
            git_lock = LOCK.split(b'[[packages.wheels]]')[0] + (
                '[packages.vcs]\ntype = "git"\nurl = "https://example.invalid/helper.git"\n'
                'commit-id = "' + 'b' * 40 + '"\nsubdirectory = "packages/helper"\n'
            ).encode()
            (project / 'nodephell.lock.toml').write_bytes(git_lock)
            script = b'#!/bin/sh\nexit 73\n'
            (project / 'launch.sh').write_bytes(script)
            destination = export_configuration(project, root / 'collection', include=('launch.sh',))
            report = json.loads((destination / 'contribution-review.json').read_text())
            git = next(f for f in report['findings'] if f['kind'] == 'package')
            self.assertEqual(git['facts']['commit'], 'b' * 40)
            self.assertEqual(git['facts']['subdirectory'], 'packages/helper')
            support = next(f for f in report['findings'] if f['kind'] == 'support-file')
            self.assertEqual(support['facts']['sha256'], hashlib.sha256(script).hexdigest())
            self.assertEqual((project / 'nodephell.lock.toml').read_bytes(), git_lock)
