# SPDX-License-Identifier: GPL-3.0-only

"""Native commands and the shared-configuration browser."""

from __future__ import annotations

import argparse
import json
from pathlib import Path
import shlex

from .catalogue import (
    CATALOGUE, Collection, build_catalogue, check_catalogue, detected_platform,
    export_configuration, identify_project,
    import_configuration, matching_entries, repository_setting,
)
from .errors import NodePhellError, style_text
from .metadata import LOCK_FILENAMES, lock_matches_project_definition
from .terminal_input import choose_name, read_browser_choice


def catalogue_command(arguments: list[str]) -> int:
    try:
        return _catalogue_command(arguments)
    except OSError as error:
        raise NodePhellError(f"catalogue operation failed: {error}") from error


def _catalogue_command(arguments: list[str]) -> int:
    parser = argparse.ArgumentParser(prog="nodephell catalogue", description="Find, import, and share dependency configurations.")
    common = argparse.ArgumentParser(add_help=False)
    common.add_argument("--repository", help="local collection directory or static HTTPS base URL")
    common.add_argument("--offline", action="store_true", help="use only local or cached files")
    common.add_argument("--refresh", action="store_true", help="revalidate the remote catalogue now")
    common.add_argument("--project", type=Path, default=Path.cwd(), help="current project directory")
    commands = parser.add_subparsers(dest="command", required=True)
    for name in ("browse", "search"):
        command = commands.add_parser(name, parents=[common])
        command.add_argument("query", nargs="?", default="", help="project, tested version, or configuration text")
    use = commands.add_parser("import", parents=[common], help="preview and copy one configuration into a project")
    use.add_argument("identifier", help="project/version/configuration")
    use.add_argument("--replace", action="store_true", help="allow replacement of differing original files")
    use.add_argument("--yes", action="store_true", help="accept the displayed import plan")
    backup = use.add_mutually_exclusive_group()
    backup.add_argument("--backup", dest="backup", action="store_true", default=None, help="back up originals before retrieving new files")
    backup.add_argument("--no-backup", dest="backup", action="store_false", help="replace originals without keeping a backup")
    use.add_argument("--in-place", action="store_true", help="use --project directly instead of the configuration's checkout subdirectory")
    build = commands.add_parser("build", help="generate catalogue.json from a local collection")
    build.add_argument("repository", type=Path)
    check = commands.add_parser("check", help="check complete contribution metadata and catalogue freshness without changing files")
    check.add_argument("repository", type=Path)
    audit = commands.add_parser("audit", help="inspect dependency origins and produce a source-review queue without installing code")
    audit.add_argument("repository", type=Path)
    audit.add_argument("--policy", type=Path, help="trusted maintainer policy; CI must use the base branch version")
    audit.add_argument("--offline", action="store_true", help="verify PyPI only against fresh cached release records")
    audit.add_argument("--cache-dir", type=Path, help="trusted metadata cache outside the contribution checkout")
    audit.add_argument("--report", type=Path, help="write the complete machine-readable review report")
    audit.add_argument("--markdown", type=Path, help="write the pending/rejected review queue for CI summaries")
    source = commands.add_parser("source", help="show or set the default collection location")
    source.add_argument("location", nargs="?")
    export = commands.add_parser("export", help="prepare a contribution directory without uploading it")
    export.add_argument("repository", type=Path)
    export.add_argument("--project", type=Path, default=Path.cwd())
    export.add_argument("--project-name")
    export.add_argument("--version")
    export.add_argument("--configuration", help="configuration name; defaults to the detected target platform")
    export.add_argument("--upstream")
    export.add_argument("--tested-version", action="append", default=[])
    export.add_argument("--metadata", type=Path, help="formatted contribution descriptor; otherwise uses project nodephell-share.toml when present")
    export.add_argument("--notes", default="")
    export.add_argument("--include", action="append", default=[], help="additional project-relative file; repeat for scripts or licenses")
    export.add_argument("--omit-project", action="store_true", help="omit pyproject.toml when the upstream project already supplies it")
    export.add_argument("--target-directory", help="override the automatically detected dependency directory inside the checkout")
    options = parser.parse_args(arguments or ["browse"])
    if options.command == "source":
        print(repository_setting(options.location))
        return 0
    if options.command == "build":
        catalogue = build_catalogue(options.repository, strict=True)
        print(f"Wrote {options.repository / CATALOGUE}: {len(catalogue['entries'])} configuration(s)")
        return 0
    if options.command == "check":
        catalogue = check_catalogue(options.repository)
        print(f"Catalogue checks passed: {len(catalogue['entries'])} configuration(s)")
        return 0
    if options.command == "audit":
        from .catalogue import _atomic, _json
        from .source_review import audit_sources, markdown_report
        print("Reviewing declared sources; only PyPI metadata may be retrieved. No package or submitted code is downloaded or executed.")
        report = audit_sources(options.repository, policy_path=options.policy, cache=options.cache_dir, offline=options.offline)
        if options.report:
            _atomic(options.report, _json(report))
        if options.markdown:
            _atomic(options.markdown, markdown_report(report).encode("utf-8"))
        print("Source results: " + json.dumps(report["counts"], sort_keys=True))
        for finding in report["findings"]:
            if finding["status"] in {"verified-pypi", "approved"}:
                continue
            print(f"{finding['status']}: {finding['kind']} — {finding['reason']}")
            print("  Review ID: " + finding["id"])
            print("  " + json.dumps(finding["facts"], sort_keys=True, ensure_ascii=True))
        print("Every submission still requires human review before merging.")
        return 0 if report["passed"] else 2
    if options.command == "export":
        target = export_configuration(
            options.project, options.repository, project_name=options.project_name,
            version=options.version, configuration=options.configuration,
            upstream=options.upstream, tested_versions=tuple(options.tested_version),
            notes=options.notes, include=tuple(options.include), metadata_file=options.metadata,
            omit_project=options.omit_project, target_directory=options.target_directory,
        )
        print(f"Exported contribution files to {target}")
        build_catalogue(options.repository, strict=True)
        print(f"Updated {options.repository / CATALOGUE}")
        print("Metadata and README were generated from the checkout and any supplied recipe.")
        print("Prepared contribution-review.json and contribution-review.md for this configuration, offline.")
        print("The inventory does not approve sources. Maintainers must verify them with a trusted policy.")
        print("Share only configurations you have run successfully. Nothing was uploaded.")
        return 0
    collection = Collection(options.repository)
    data = collection.catalogue(refresh=options.refresh, offline=options.offline)
    print(f"Repository: {collection.location} ({collection.status})")
    if options.command == "import":
        entry = next((item for item in data["entries"] if item["id"] == options.identifier), None)
        if entry is None:
            raise NodePhellError(f"configuration not found: {options.identifier}")
        show_entry(entry)
        target = import_configuration(
            collection, entry, options.project, replace=options.replace, offline=options.offline,
            in_place=options.in_place,
            confirm=lambda: options.yes or _yes(_import_question(collection, options.offline)),
            confirm_backup=lambda: options.backup if options.backup is not None else True if options.yes else _backup_question(),
        )
        if target is not None:
            next_step(target)
        return 0
    identity = identify_project(options.project)
    matches = matching_entries(data["entries"], identity, options.query)
    if options.command == "search":
        for entry, reasons in matches:
            print(f"{entry['id']}  {entry.get('summary', '')}")
            if reasons:
                print("  " + "; ".join(reasons))
        if not matches:
            print("No matching configurations.")
        return 0
    try:
        browse(collection, matches, options.project, offline=options.offline)
    except (EOFError, KeyboardInterrupt):
        print("\nCatalogue browser closed.")
    return 0


def _yes(message: str) -> bool:
    try:
        return input(message).strip().lower() in {"y", "yes"}
    except (EOFError, KeyboardInterrupt):
        return False


def _import_question(collection: Collection, offline: bool) -> str:
    if collection.remote and not offline:
        return "Download any uncached files and import this configuration? [y/N]: "
    if collection.remote:
        return "Import these files from the cache? [y/N]: "
    return "Import these files from the local collection? [y/N]: "


def _backup_question() -> bool:
    while True:
        try:
            answer = input("Back up the original files first? [Y/n]: ").strip().lower()
        except (EOFError, KeyboardInterrupt) as error:
            raise NodePhellError("Import cancelled; project files were not changed.") from error
        if answer in {"", "y", "yes"}:
            return True
        if answer in {"n", "no"}:
            return False
        print("Choose yes to keep backups of the originals, or no to replace them without backups.")


def host_platform() -> str:
    return detected_platform()


def show_entry(entry: dict, reasons: tuple[str, ...] = (), say=None) -> None:
    say = print if say is None else say
    say(style_text("\n" + entry["id"], "heading"))
    say(entry.get("summary", ""))
    say(f"Upstream: {entry.get('upstream') or 'not recorded'}")
    say("Tested versions: " + (", ".join(entry.get("tested-versions", [])) or "not recorded"))
    say("Tested commits: " + (", ".join(entry.get("tested-commits", [])) or "not recorded"))
    if entry.get("source-commit"):
        say("Checkout base commit: " + entry["source-commit"])
    if entry.get("working-tree-changes"):
        say("Modified tracked files at export: " + ", ".join(entry["working-tree-changes"]))
    if reasons:
        say("Match: " + "; ".join(reasons))
    platforms = entry.get("platforms", [])
    say("Platforms: " + (", ".join(platforms) or "not recorded"))
    if platforms and host_platform() not in platforms:
        say(style_text(f"This machine reports {host_platform()}; the recorded platform differs.", "warning"))
    if entry.get("target-directory"):
        say("Checkout dependency directory: " + entry["target-directory"])
    if entry.get("notes"):
        say(entry["notes"])


def next_step(root: Path) -> None:
    print(f"Next, in {root}:")
    if any((root / name).is_file() for name in LOCK_FILENAMES):
        try:
            matches = lock_matches_project_definition(root)
        except NodePhellError:
            matches = False
        if matches or not (root / "pyproject.toml").is_file():
            print("  nodephell install")
        else:
            print("The supplied lock does not match this checkout's dependency inputs.")
            print("Use the recorded upstream revision to reproduce it, or run 'nodephell sync' to resolve this checkout again.")
    else:
        print("  nodephell sync")
    print("Review the configuration README for application and operating-system steps.")


def browse(collection: Collection, matches: list, project: Path, *, offline: bool = False) -> None:
    if not matches:
        print("No matching configurations.")
        return
    suggested = [(entry, reasons) for entry, reasons in matches if reasons]
    if suggested:
        print(style_text("Suggested for this project:", "heading"))
        for entry, reasons in suggested:
            print(f"  {entry['id']}: {'; '.join(reasons)}")
    all_matches = matches
    page = 0
    while True:
        projects = sorted({entry["id"].split("/")[0] for entry, _ in matches}, key=str.casefold)
        name, page = choose_name(projects, page, read_browser_choice, print, label="Project", search=True)
        if name is None:
            return
        if name == "/":
            query = input("Search projects, tested versions, or configurations (blank clears): ").strip()
            identity = identify_project(project)
            matches = matching_entries([entry for entry, _ in all_matches], identity, query)
            if not matches:
                print("No matching configurations; showing the previous list.")
                matches = all_matches
            page = 0
            continue
        candidates = [(entry, reasons) for entry, reasons in matches if entry["id"].split("/")[0] == name]
        versions = sorted({entry["id"].split("/")[1] for entry, _ in candidates})
        version, _ = choose_name(versions, 0, read_browser_choice, print, label="Version")
        if version is None:
            continue
        configurations = [(entry, reasons) for entry, reasons in candidates if entry["id"].split("/")[1] == version]
        labels = [entry["id"].split("/")[2] for entry, _ in configurations]
        selected, _ = choose_name(labels, 0, read_browser_choice, print, label="Configuration")
        if selected is None:
            continue
        entry, reasons = next((entry, reasons) for entry, reasons in configurations if entry["id"].endswith("/" + selected))
        show_entry(entry, reasons)
        while True:
            print(f"  {style_text('[r]', 'option')} Read instructions   {style_text('[i]', 'option')} Import   [Enter] Back")
            try:
                action = input("Choose: ").strip().lower()
            except (EOFError, KeyboardInterrupt):
                return
            if not action:
                break
            if action == "r":
                readme = next((file for file in entry["files"] if file["path"] == "README.md"), None)
                text = collection.file(entry, readme, offline=offline).decode("utf-8", errors="replace") if readme else "No README supplied."
                print("".join(c for c in text if ord(c) >= 32 and ord(c) != 127 or c in "\n\t"))
            elif action == "i":
                target = import_configuration(
                    collection, entry, project, replace=True, offline=offline,
                    confirm=lambda: _yes(_import_question(collection, offline)),
                    confirm_backup=_backup_question,
                )
                if target is not None:
                    next_step(target)
                break


def suggest_cached(project: Path) -> None:
    """Offer a next command using only an already cached or local catalogue."""
    try:
        collection = Collection()
        if collection.remote and not (collection.cache / CATALOGUE).is_file():
            return
        data = collection.catalogue(offline=True)
        matches = matching_entries(data["entries"], identify_project(project))
    except NodePhellError:
        return
    relevant = [entry["id"] for entry, reasons in matches if reasons]
    if relevant:
        print("Shared configurations may fit this project: " + ", ".join(relevant))
        print("Browse them with 'nodephell catalogue browse --project " + shlex.quote(str(project)) + "'.")
