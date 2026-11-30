# SPDX-License-Identifier: GPL-3.0-only

from dataclasses import replace
import json
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest.mock import patch

from nodephell.errors import NodePhellError
from nodephell.installer import install_release
from nodephell.maintenance import remove_unused_releases, validate_store
from nodephell.metadata import (
    PackagePin, Project, load_project, load_project_definition,
    lock_matches_project_definition, parse_package_requirement,
)
from nodephell.resolver import _parse_report, resolve_and_write_lock
from nodephell.references import record_project_reference
from nodephell.runtime import Runtime
from nodephell.store import (
    PackageSelection, inspect_packages, release_matches, stored_release_path,
    write_release_manifest,
)
from nodephell.vcs import GitArtifact, parse_git_requirement


REPOSITORY = "https://example.invalid/demo.git"
COMMIT = "a" * 40


def runtime(root: Path, version: str = "3.12.3") -> Runtime:
    return Runtime("cpython", version, root / "python", "cpython-312-linux-gnu", "linux-x86_64")


def report(source: GitArtifact) -> dict:
    return {
        "install": [{
            "metadata": {"name": "demo", "version": "1.0"},
            "download_info": {
                "url": source.url,
                "vcs_info": {
                    "vcs": "git", "commit_id": source.commit_id,
                    **({"requested_revision": source.requested_revision}
                       if source.requested_revision is not None else {}),
                },
                **({"subdirectory": source.subdirectory}
                   if source.subdirectory is not None else {}),
            },
        }],
    }


def write_installed(target: Path, source: GitArtifact) -> None:
    info = target / "demo-1.0.dist-info"
    info.mkdir(parents=True)
    (info / "METADATA").write_text("Metadata-Version: 2.1\nName: demo\nVersion: 1.0\n")
    (info / "direct_url.json").write_text(json.dumps(report(source)["install"][0]["download_info"]))
    (target / "demo.py").write_text('VERSION = "1.0"\n')


class GitSourceTests(unittest.TestCase):
    def test_declarations_preserve_extras_markers_and_requested_ref(self):
        for ref in (None, "main", "v1.0", COMMIT, "refs/pull/12/head"):
            for base in (REPOSITORY, "ssh://git@example.invalid/demo.git"):
                url = f"git+{base}" + (f"@{ref}" if ref else "")
                url += "#subdirectory=packages/demo"
                with self.subTest(url=url):
                    requirement = parse_package_requirement(
                        f"demo[fast] @ {url} ; python_version >= '3.12'"
                    )
                    self.assertEqual(parse_git_requirement(requirement.url), (base, ref, "packages/demo"))
                    self.assertEqual(requirement.extras, ("fast",))
                    self.assertEqual(requirement.marker, "python_version >= '3.12'")
                    self.assertIn(" ; python_version", requirement.text)

    def test_rejects_unsafe_or_ambiguous_declaration_urls(self):
        for url in (
            "git+http://example.invalid/demo.git", "git+git://example.invalid/demo.git",
            "git+file:///tmp/demo", "git+https://name:secret@example.invalid/demo.git",
            "git+ssh://git:secret@example.invalid/demo.git", f"git+{REPOSITORY}@",
            f"git+{REPOSITORY}?token=secret", f"git+{REPOSITORY}#egg=demo",
            f"git+{REPOSITORY}#subdirectory=../outside",
            f"git+{REPOSITORY}#subdirectory=%2Foutside",
            f"git+{REPOSITORY}#subdirectory=one&subdirectory=two",
            f"git+{REPOSITORY}#subdirectory=one%5Ctwo",
            f"git+{REPOSITORY}#subdirectory=",
            "git+https://[invalid/demo.git",
            "git+https://example.invalid:bad/demo.git",
        ):
            with self.subTest(url=url), self.assertRaises(NodePhellError):
                parse_package_requirement(f"demo @ {url}")

    def test_source_identity_ignores_requested_ref_but_separates_sources(self):
        source = GitArtifact(REPOSITORY, COMMIT, "main")
        self.assertEqual(source.sha256, replace(source, requested_revision="v1.0").sha256)
        for other in (
            replace(source, url="https://other.invalid/demo.git"),
            replace(source, commit_id="b" * 40),
            replace(source, subdirectory="packages/demo"),
        ):
            self.assertNotEqual(source.sha256, other.sha256)
        self.assertIn(f"@{COMMIT}", source.requirement_url)
        self.assertNotIn("main", source.requirement_url)
        self.assertEqual(source.hashes, ())

    def test_rejects_non_git_or_incomplete_report_identity(self):
        source = GitArtifact(REPOSITORY, COMMIT)
        for change in ({"vcs": "hg"}, {"commit_id": "main"}, {"commit_id": "abc123"}, {"commit_id": None}):
            data = report(source)
            data["install"][0]["download_info"]["vcs_info"].update(change)
            with self.subTest(change=change), self.assertRaises(NodePhellError):
                _parse_report(data)

    def test_report_rejects_two_commits_with_same_package_version(self):
        first = report(GitArtifact(REPOSITORY, COMMIT))
        first["install"].extend(report(GitArtifact(REPOSITORY, "b" * 40))["install"])
        with self.assertRaisesRegex(NodePhellError, "conflicting sources"):
            _parse_report(first)

    def test_lock_round_trip_from_pyproject_and_requirements_profile(self):
        for profile in (False, True):
            with self.subTest(profile=profile), tempfile.TemporaryDirectory() as temporary:
                root = Path(temporary)
                requirement = f"demo @ git+{REPOSITORY}@main#subdirectory=packages/demo"
                (root / "pyproject.toml").write_text(
                    '[project]\nname = "project"\n' +
                    ("" if profile else f'dependencies = ["{requirement}"]\n')
                )
                project = load_project_definition(root)
                if profile:
                    (root / "requirements.txt").write_text(requirement + "\n")
                    project = replace(project, requirement_files=(Path("requirements.txt"),), replace_requirements=True)
                source = GitArtifact(REPOSITORY, COMMIT, "main", "packages/demo")
                data = report(source)
                data["install"].append({
                    "metadata": {"name": "helper", "version": "2.0"},
                    "download_info": {
                        "url": "https://example.invalid/helper-2.0-py3-none-any.whl",
                        "archive_info": {"hashes": {"sha256": "c" * 64}},
                    },
                })
                def resolve(command, **kwargs):
                    Path(command[command.index("--report") + 1]).write_text(json.dumps(data))
                    self.assertIn("-r" if profile else requirement, command)
                    return subprocess.CompletedProcess(command, 0, stdout="")
                with patch("nodephell.resolver.subprocess.run", side_effect=resolve) as run:
                    path = resolve_and_write_lock(project, runtime(root))
                self.assertEqual(path.name, "pylock.toml")
                self.assertEqual(load_project(root).packages[0].artifacts, (source,))
                self.assertEqual(load_project(root).packages[1].name, "helper")
                self.assertTrue(lock_matches_project_definition(root))
                self.assertEqual(run.call_count, 1)

    def test_lock_rejects_ambiguous_sources_or_missing_commit(self):
        for extra in ('commit-id = "main"', 'commit-id = "' + COMMIT + '"\n[packages.sdist]\nurl = "https://example.invalid/demo.tar.gz"'):
            with self.subTest(extra=extra), tempfile.TemporaryDirectory() as temporary:
                root = Path(temporary)
                (root / "pylock.toml").write_text(
                    'lock-version = "1.0"\ncreated-by = "another-tool"\n'
                    '[[packages]]\nname = "demo"\nversion = "1.0"\n'
                    '[packages.vcs]\ntype = "git"\n' + f'url = "{REPOSITORY}"\n' + extra + '\n'
                )
                with self.assertRaises(NodePhellError):
                    load_project(root)

    def test_git_store_separates_commits_subdirectories_and_runtime_builds(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            source = GitArtifact(REPOSITORY, COMMIT)
            package = PackagePin("demo", "1.0", (source,))
            first = stored_release_path(package, runtime(root), root)
            for other, python in (
                (replace(source, commit_id="b" * 40), runtime(root)),
                (replace(source, subdirectory="packages/demo"), runtime(root)),
                (source, runtime(root, "3.13.1")),
            ):
                self.assertNotEqual(first, stored_release_path(replace(package, artifacts=(other,)), python, root))

    def test_lock_rejects_duplicate_versions_from_different_git_commits(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            text = 'lock-version = "1.0"\ncreated-by = "another-tool"\n'
            for commit in (COMMIT, "b" * 40):
                text += (
                    '[[packages]]\nname = "demo"\nversion = "1.0"\n'
                    '[packages.vcs]\ntype = "git"\n'
                    f'url = "{REPOSITORY}"\ncommit-id = "{commit}"\n'
                )
            (root / "pylock.toml").write_text(text)
            with self.assertRaisesRegex(NodePhellError, "conflicting locked sources"):
                load_project(root)

    def test_cleanup_protects_referenced_git_build_and_removes_unused_commit(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            checkout = root / "project"
            checkout.mkdir()
            lock = checkout / "pylock.toml"
            lock.write_text('lock-version = "1.0"\n')
            source = GitArtifact(REPOSITORY, COMMIT)
            package = PackagePin("demo", "1.0", (source,))
            unused = replace(package, artifacts=(replace(source, commit_id="b" * 40),))
            python = runtime(root)
            for pin in (package, unused):
                target = stored_release_path(pin, python, root)
                write_installed(target, pin.artifacts[0])
                write_release_manifest(pin, python, target)
            project = Project(checkout, lock, None, (package,))
            record_project_reference(project, python, PackageSelection(()), root)
            referenced = stored_release_path(package, python, root)
            unreferenced = stored_release_path(unused, python, root)
            result = remove_unused_releases((referenced.parent, unreferenced.parent), root)
            self.assertTrue(referenced.exists())
            self.assertFalse(unreferenced.exists())
            self.assertEqual(result.removed, (unreferenced.parent,))

    def test_install_uses_locked_commit_and_reuses_verified_store_entry(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            source = GitArtifact(REPOSITORY, COMMIT, "moving-branch", "packages/demo")
            package = PackagePin("demo", "1.0", (source,))
            project = Project(root, root / "pylock.toml", None, (package,))
            python = runtime(root)
            def install(command, **kwargs):
                self.assertIn(f"demo @ git+{REPOSITORY}@{COMMIT}#subdirectory=packages/demo", command)
                self.assertNotIn("--require-hashes", command)
                self.assertIn("--no-deps", command)
                write_installed(Path(command[command.index("--target") + 1]), replace(source, requested_revision=COMMIT))
                return subprocess.CompletedProcess(command, 0, stdout="")
            with patch("nodephell.installer.subprocess.run", side_effect=install) as run:
                installed = install_release(package, project, python, root)
                self.assertEqual(installed, install_release(package, project, python, root))
                self.assertEqual(run.call_count, 1)
            self.assertTrue(release_matches(package, installed, python))
            checked = validate_store(root)
            self.assertFalse(checked.issues)

    def test_install_rejects_wrong_git_origin_without_committing(self):
        for wrong in ("commit", "repository", "subdirectory", "missing"):
            with self.subTest(wrong=wrong), tempfile.TemporaryDirectory() as temporary:
                root = Path(temporary)
                source = GitArtifact(REPOSITORY, COMMIT)
                package = PackagePin("demo", "1.0", (source,))
                project = Project(root, root / "pylock.toml", None, (package,))
                python = runtime(root)
                incorrect = {
                    "commit": replace(source, commit_id="b" * 40),
                    "repository": replace(source, url="https://other.invalid/demo.git"),
                    "subdirectory": replace(source, subdirectory="elsewhere"),
                    "missing": source,
                }[wrong]
                def install(command, **kwargs):
                    target = Path(command[command.index("--target") + 1])
                    write_installed(target, incorrect)
                    if wrong == "missing":
                        (target / "demo-1.0.dist-info/direct_url.json").unlink()
                    return subprocess.CompletedProcess(command, 0, stdout="")
                with patch("nodephell.installer.subprocess.run", side_effect=install):
                    with self.assertRaisesRegex(NodePhellError, "locked Git source"):
                        install_release(package, project, python, root)
                self.assertFalse(stored_release_path(package, python, root).exists())

    def test_matching_ordinary_and_external_versions_do_not_replace_git_commit(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            package = PackagePin("demo", "1.0", (GitArtifact(REPOSITORY, COMMIT),))
            project = Project(root, root / "pylock.toml", None, (package,))
            external = root / "external"
            write_installed(external, GitArtifact(REPOSITORY, "b" * 40))
            with patch("nodephell.store._ordinary_versions", return_value={"demo": "1.0"}):
                inspected = inspect_packages(project, runtime(root), root, (external,))
            self.assertEqual(inspected.missing_packages, (package,))
            self.assertEqual(inspected.selection.ordinary_packages, ())
