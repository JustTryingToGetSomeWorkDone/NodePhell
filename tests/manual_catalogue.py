#!/usr/bin/python3
# SPDX-License-Identifier: GPL-3.0-only

"""Manual live catalogue transfer checks; no runtimes or packages are installed."""

from __future__ import annotations

import argparse
import json
from pathlib import Path
import shutil
import sys
import tempfile
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from nodephell.catalogue import (  # noqa: E402
    DEFAULT_REPOSITORY, Collection, check_catalogue, import_configuration,
)
from nodephell.errors import NodePhellError  # noqa: E402
from nodephell.metadata import lock_matches_project_definition  # noqa: E402


IDENTIFIER = "pcb-timelapse/1.0.0/linux-x86_64"
ORIGINAL = b"# Original local dependency metadata.\n"
README = b"Original project README; do not replace.\n"


class Checks:
    def __init__(self, root: Path):
        self.root = root
        self.home = root / "isolated-home"
        self.requests = []

    def note(self, message: str) -> None:
        print(message, flush=True)
        with (self.root / "results.log").open("a", encoding="utf-8") as log:
            log.write(message + "\n")

    def collection(self, repository: str, home: Path | None = None) -> Collection:
        collection = Collection(repository, self.home if home is None else home)
        fetch = collection._fetch
        def traced(path, headers=None):
            self.requests.append((path, dict(headers or {})))
            self.note("HTTPS retrieval: " + path)
            return fetch(path, headers)
        collection._fetch = traced
        return collection

    def project(self, name: str, entry: dict, *, original: bool = False):
        checkout = self.root / "projects" / name
        target = checkout / entry.get("target-directory", "")
        target.mkdir(parents=True)
        (target / "README.md").write_bytes(README)
        if original:
            (target / "pyproject.toml").write_bytes(ORIGINAL)
        return checkout, target

    def transfer(self, collection, entry, checkout, **options):
        return import_configuration(
            collection, entry, checkout, user_home=self.home,
            announce=self.note, **options,
        )

    def run(self, repository: str, local_collection: Path | None) -> None:
        collection = self.collection(repository)
        data = collection.catalogue(refresh=True)
        if collection.status != "downloaded catalogue":
            raise RuntimeError("the initial catalogue was not retrieved live")
        self.note(f"Published entries: {len(data['entries'])}")
        if local_collection is not None:
            local = check_catalogue(local_collection)
            if data != local:
                raise RuntimeError("published catalogue differs from the local collection; check both revisions")
        self.note("PASS: published catalogue downloaded and verified")

        before = len(self.requests)
        assert collection.catalogue() == data
        assert len(self.requests) == before, "ordinary lookup unexpectedly contacted the server"
        self.note("PASS: ordinary catalogue lookup reused its cache without HTTP")

        refreshed = collection.catalogue(refresh=True)
        assert refreshed == data, "catalogue changed during this test; rerun against a stable snapshot"
        assert len(self.requests) == before + 1, "refresh did not contact the server"
        assert "stale" not in collection.status, "refresh failed and fell back to stale data"
        self.note("Refresh result: " + collection.status)
        self.note("Conditional request headers: " + json.dumps(self.requests[-1][1]))
        self.note("PASS: explicit catalogue refresh completed live")

        entry = next(entry for entry in data["entries"] if entry["id"] == IDENTIFIER)
        for file in entry["files"]:
            expected = collection.file(entry, file)
            before = len(self.requests)
            assert collection.file(entry, file) == expected
            assert len(self.requests) == before, "cached file was downloaded again"
        self.note("PASS: individual configuration files verified and reused from cache")

        def forbidden(*args, **kwargs):
            raise RuntimeError("unexpected retrieval in a no-retrieval check")

        checkout, target = self.project("new-files", entry)
        with patch.object(collection, "_fetch", side_effect=forbidden):
            assert collection.catalogue(offline=True) == data
            result = self.transfer(
                collection, entry, checkout, offline=True,
                confirm=lambda: True, confirm_backup=forbidden,
            )
        assert result == target
        assert lock_matches_project_definition(target), "imported lock no longer matches its declaration"
        assert (target / "README.md").read_bytes() == README
        assert not (target / ".nodephell").exists(), "new files created an unnecessary backup directory"
        self.note("PASS: offline import preserved the lock and README, with no backup prompt or folder")

        cancelled, empty = self.project("cancelled", entry)
        with patch.object(collection, "file", side_effect=forbidden):
            assert self.transfer(
                collection, entry, cancelled, confirm=lambda: False,
                confirm_backup=forbidden,
            ) is None
        assert not (empty / "pyproject.toml").exists()
        assert not (empty / ".nodephell").exists()
        self.note("PASS: cancelling import retrieved no payload and changed no project inputs")

        replacement = self.collection(repository, self.root / "replacement-cache")
        checkout, originals = self.project("with-backup", entry, original=True)
        retrieve = replacement.file
        def after_backup(*args, **kwargs):
            backups = list((originals / ".nodephell/catalogue-backups").iterdir())
            assert len(backups) == 1, "backup was not complete before retrieval"
            assert (backups[0] / "pyproject.toml").read_bytes() == ORIGINAL
            assert (originals / "pyproject.toml").read_bytes() == ORIGINAL
            return retrieve(*args, **kwargs)
        before = len(self.requests)
        with patch.object(replacement, "file", side_effect=after_backup):
            self.transfer(
                replacement, entry, checkout, replace=True,
                confirm=lambda: True, confirm_backup=lambda: True,
            )
        assert len(self.requests) > before, "replacement did not test live payload retrieval"
        assert lock_matches_project_definition(originals)
        self.note("PASS: requested originals were backed up before live payload downloads")

        checkout, without_backup = self.project("without-backup", entry, original=True)
        with patch.object(collection, "_fetch", side_effect=forbidden):
            self.transfer(
                collection, entry, checkout, offline=True, replace=True,
                confirm=lambda: True, confirm_backup=lambda: False,
            )
        assert not (without_backup / ".nodephell").exists()
        assert lock_matches_project_definition(without_backup)
        self.note("PASS: backup decline imported the files without creating backups")

        with patch.object(collection, "file", side_effect=forbidden):
            self.transfer(
                collection, entry, checkout, offline=True,
                confirm=lambda: True, confirm_backup=forbidden,
            )
        self.note("PASS: unchanged originals required neither retrieval nor backups")

        cold = self.collection(repository, self.root / "empty-cache")
        with patch.object(cold, "_fetch", side_effect=forbidden):
            try:
                cold.catalogue(offline=True)
            except NodePhellError as error:
                assert "cached" in str(error)
            else:
                raise RuntimeError("offline catalogue lookup succeeded without a cached index")
        self.note("PASS: offline lookup correctly rejected a missing cache without HTTP")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--repository", default=DEFAULT_REPOSITORY, help="static HTTPS collection base URL")
    parser.add_argument("--local-collection", type=Path, help="also compare the published index against this local clone")
    options = parser.parse_args()
    if not options.repository.startswith("https://"):
        parser.error("this live transfer test requires an HTTPS repository")
    temporary = Path(tempfile.gettempdir())
    free = shutil.disk_usage(temporary).free
    print(f"Free space at {temporary}: {free / 2**30:.1f} GiB")
    if free < 32 * 2**20:
        parser.error("at least 32 MiB free is required for the small transfer fixtures")
    root = Path(tempfile.mkdtemp(prefix="nodephell-catalogue-validation-"))
    checks = Checks(root)
    checks.note(f"Disposable projects, isolated caches, and log retained at {root}")
    checks.note("No Python runtimes, dependency packages, or application models will be installed.")
    try:
        checks.run(options.repository, options.local_collection)
    except (NodePhellError, RuntimeError, AssertionError, OSError, ValueError, StopIteration) as error:
        checks.note(f"FAIL: {type(error).__name__}: {error}")
        checks.note(f"Inspect {root / 'results.log'}; no test files were removed.")
        return 1
    checks.note("PASS: all requested catalogue checks completed")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
