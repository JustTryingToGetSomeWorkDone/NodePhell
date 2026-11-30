#!/usr/bin/python3
# SPDX-License-Identifier: GPL-3.0-only

"""Manual Git integration checks. Creates retained fixtures; uses the real store."""

from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
import shlex
import shutil
import subprocess
import sys
import tempfile
import tomllib


class Checks:
    def __init__(self, root: Path, executable: Path):
        self.root = root
        self.executable = executable
        self.environment = dict(os.environ)
        self.environment["GIT_TERMINAL_PROMPT"] = "0"
        self.environment.setdefault("GIT_SSH_COMMAND", "ssh -o BatchMode=yes")
        self.log = root / "results.log"

    def run(self, command: list[str], cwd: Path) -> str:
        print("\n$ " + shlex.join(command), flush=True)
        with self.log.open("a", encoding="utf-8") as log:
            log.write(f"\nDirectory: {cwd}\n$ {shlex.join(command)}\n")
            with subprocess.Popen(
                command, cwd=cwd, env=self.environment,
                stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True,
            ) as process:
                output = []
                for line in process.stdout:
                    print(line, end="", flush=True)
                    log.write(line)
                    output.append(line)
                status = process.wait()
            if status:
                raise RuntimeError(f"command failed with status {status}; see {self.log}")
        return "".join(output)

    def nodephell(self, cwd: Path, *arguments: str) -> str:
        return self.run([str(self.executable), *arguments], cwd)

    def reuse(self, project: Path) -> None:
        output = self.nodephell(project, "install")
        assert "All exact releases are already available." in output, output

    def git(self, cwd: Path, *arguments: str) -> str:
        return self.run(["git", *arguments], cwd).strip()

    def note(self, message: str) -> None:
        print(message, flush=True)
        with self.log.open("a", encoding="utf-8") as log:
            log.write(message + "\n")

    def consumer(self, name: str, dependency: str) -> Path:
        project = self.root / name
        project.mkdir()
        (project / "pyproject.toml").write_text(
            '[project]\nname = "git-validation"\n'
            'requires-python = ">=3.12,<3.13"\n'
            f'dependencies = [{json.dumps(dependency)}]\n', encoding="utf-8",
        )
        return project

    def source(self, project: Path, name: str) -> tuple[dict, bytes]:
        paths = [project / filename for filename in ("nodephell.lock.toml", "pylock.toml")]
        locks = [path for path in paths if path.is_file()]
        if len(locks) != 1:
            raise RuntimeError("expected exactly one project lock")
        raw = locks[0].read_bytes()
        data = tomllib.loads(raw.decode("utf-8"))
        package = next(p for p in data["packages"] if p["name"] == name)
        return package["vcs"], raw

    def module(self, project: Path, module: str, value: str) -> Path:
        code = (
            f"import {module} as m; import json; from pathlib import Path; "
            f"assert m.VALUE == {value!r}, m.VALUE; "
            "print('NODEPHELL_TEST_JSON:' + json.dumps(str(Path(m.__file__).resolve())))"
        )
        output = self.nodephell(project, "run", "-c", code)
        line = next(line for line in output.splitlines() if line.startswith("NODEPHELL_TEST_JSON:"))
        return Path(json.loads(line.partition(":")[2]))

    def fixture(self) -> None:
        repository = self.root / "source.git"
        repository.mkdir()
        self.git(repository, "init", "--initial-branch=main")
        write_package(repository, "nodephell-git-fixture", "nodephell_git_fixture", "first")
        subdirectory = repository / "packages" / "nested"
        subdirectory.mkdir(parents=True)
        write_package(subdirectory, "nodephell-git-nested", "nodephell_git_nested", "nested")
        first = self.commit(repository, "Initial fixture")

        # Scope Git's transport substitution to these child processes. No global
        # Git settings or remote repositories are changed. Pip retains the
        # HTTPS origin, while Git clones a controlled local repository.
        remote = f"https://nodephell-fixture.invalid/{self.root.name}/source.git"
        count = int(self.environment.get("GIT_CONFIG_COUNT", "0"))
        self.environment[f"GIT_CONFIG_KEY_{count}"] = f"url.{repository.as_uri()}.insteadOf"
        self.environment[f"GIT_CONFIG_VALUE_{count}"] = remote
        self.environment["GIT_CONFIG_COUNT"] = str(count + 1)

        project = self.consumer("moving-branch", f"nodephell-git-fixture @ git+{remote}@main")
        self.nodephell(project, "sync")
        source, original_lock = self.source(project, "nodephell-git-fixture")
        assert source["commit-id"] == first, source
        assert source["requested-revision"] == "main", source
        old_path = self.module(project, "nodephell_git_fixture", "first")

        (repository / "nodephell_git_fixture.py").write_text('VALUE = "second"\n')
        second = self.commit(repository, "Move main without changing the package version")
        assert first != second
        self.reuse(project)
        self.nodephell(project, "sync")
        source, retained_lock = self.source(project, "nodephell-git-fixture")
        assert retained_lock == original_lock, "install/sync unexpectedly changed the lock"
        self.module(project, "nodephell_git_fixture", "first")
        self.note("PASS: moving main leaves install and unchanged sync pinned to the old commit")

        self.nodephell(project, "update")
        source, _ = self.source(project, "nodephell-git-fixture")
        assert source["commit-id"] == second, source
        self.nodephell(project, "install")
        new_path = self.module(project, "nodephell_git_fixture", "second")
        assert old_path != new_path, "different commits shared an installed module path"
        assert old_path.is_file() and '"first"' in old_path.read_text(), "old build was replaced"
        self.note("PASS: update follows main; both commits keep separate builds at version 1.0")

        nested = self.consumer(
            "subdirectory", f"nodephell-git-nested @ git+{remote}@main#subdirectory=packages/nested",
        )
        self.nodephell(nested, "sync")
        source, _ = self.source(nested, "nodephell-git-nested")
        assert source["commit-id"] == second, source
        assert source["subdirectory"] == "packages/nested", source
        self.module(nested, "nodephell_git_nested", "nested")
        self.reuse(nested)
        self.note("PASS: repository subdirectory builds, imports, locks, and reuses successfully")

    def commit(self, repository: Path, message: str) -> str:
        self.git(repository, "add", ".")
        self.git(
            repository, "-c", "user.name=NodePhell Test", "-c",
            "user.email=nodephell-test@example.invalid", "-c", "commit.gpgSign=false",
            "commit", "-m", message,
        )
        return self.git(repository, "rev-parse", "HEAD")

    def ssh(self) -> None:
        project = self.consumer(
            "ssh", "itsdangerous @ git+ssh://git@github.com/pallets/itsdangerous.git@2.2.0",
        )
        self.nodephell(project, "sync")
        source, _ = self.source(project, "itsdangerous")
        assert source["url"] == "ssh://git@github.com/pallets/itsdangerous.git", source
        assert source["commit-id"] == "096c8d42545d3b68ea21a4f890fb2b2d8979c0bd", source
        self.nodephell(
            project, "run", "-c",
            'from itsdangerous import URLSafeSerializer; import importlib.metadata as m; '
            's = URLSafeSerializer("smoke-test"); '
            'assert s.loads(s.dumps({"ok": True})) == {"ok": True}; '
            'assert m.version("itsdangerous") == "2.2.0"; print("SSH sign/verify passed")',
        )
        self.reuse(project)
        self.note("PASS: SSH authentication, commit locking, application execution, and reuse")


def write_package(root: Path, distribution: str, module: str, value: str) -> None:
    (root / "pyproject.toml").write_text(
        '[build-system]\nrequires = ["setuptools>=68"]\n'
        'build-backend = "setuptools.build_meta"\n'
        f'[project]\nname = "{distribution}"\nversion = "1.0"\n'
        f'[tool.setuptools]\npy-modules = ["{module}"]\n', encoding="utf-8",
    )
    (root / f"{module}.py").write_text(f'VALUE = "{value}"\n', encoding="utf-8")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--case", choices=("all", "fixture", "ssh"), default="all")
    arguments = parser.parse_args()
    for directory in (Path.home(), Path(tempfile.gettempdir())):
        free = shutil.disk_usage(directory).free
        print(f"Free space at {directory}: {free / 2**30:.1f} GiB")
        if free < 256 * 2**20:
            parser.error("at least 256 MiB free is required; additional downloads may need more")
    if shutil.which("git") is None:
        parser.error("Git must be installed")
    executable = Path(__file__).resolve().parents[1] / "bin" / "nodephell"
    root = Path(tempfile.mkdtemp(prefix="nodephell-git-validation-", dir=Path.home()))
    checks = Checks(root, executable)
    checks.note(f"Fixtures and logs retained at {root}")
    try:
        if arguments.case in {"all", "fixture"}:
            checks.fixture()
        if arguments.case in {"all", "ssh"}:
            checks.ssh()
    except (AssertionError, RuntimeError, OSError, ValueError, StopIteration) as error:
        checks.note(f"FAIL: {error}")
        checks.note(f"Inspect {checks.log}; no test files were removed.")
        return 1
    checks.note("PASS: all requested Git integration checks completed")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
