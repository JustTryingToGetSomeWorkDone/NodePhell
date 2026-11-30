<!-- SPDX-License-Identifier: GPL-3.0-only -->

# Git dependency validation

At the Git-feature validation milestone, all 270 tests passed, including 13
Git-source tests. The subsequent catalogue work expands the suite to 303 tests.
Coverage includes direct-reference parsing, immutable lock round trips with
transitive archive dependencies, requirements profiles, subdirectories,
commit-specific storage, origin verification, reuse, and reference-protected
cleanup. Resolver and installer subprocesses are mocked in these tests.

The real HTTPS clone/build/install smoke test passed on 2026-11-30. It reused
managed CPython 3.12.15, installed ItsDangerous 2.2.0, passed the signing and
verification assertion, and reused the release on a second installation.

To repeat it, run the following from the NodePhell source checkout. The commands
create a separate project, use the
checkout's CLI directly, and may download source and build dependencies. Check
free space first; do not proceed if there is insufficient room.

```sh
cd /path/to/NodePhell
nodephell_git_test_bin="$PWD/bin/nodephell"
df -h "$HOME" /tmp
nodephell_git_test_dir=$(mktemp -d "$HOME/nodephell-git-smoke-XXXXXX")
cd "$nodephell_git_test_dir"

cat > pyproject.toml <<'TOML'
[project]
name = "git-source-smoke"
requires-python = ">=3.12,<3.13"
dependencies = [
    "itsdangerous @ git+https://github.com/pallets/itsdangerous.git@2.2.0",
]
TOML

"$nodephell_git_test_bin" sync
"$nodephell_git_test_bin" run -c 'import importlib.metadata as m; from itsdangerous import URLSafeSerializer; s = URLSafeSerializer("smoke-test"); assert s.loads(s.dumps({"ok": True})) == {"ok": True}; print(m.version("itsdangerous"))'
"$nodephell_git_test_bin" run -c 'from pathlib import Path; import tomllib; p = next(p for p in (Path("nodephell.lock.toml"), Path("pylock.toml")) if p.exists()); lock = tomllib.loads(p.read_text()); package = next(p for p in lock["packages"] if p["name"] == "itsdangerous"); source = package["vcs"]; assert source["type"] == "git"; assert source["requested-revision"] == "2.2.0"; assert len(source["commit-id"]) == 40; int(source["commit-id"], 16); print(source)'
"$nodephell_git_test_bin" install
```

Expected results:

- Synchronization succeeds, and the sign/verify smoke test prints `2.2.0`.
- The lock contains `[packages.vcs]` with the repository URL and a full commit
  ID. `requested-revision` retains the tag only as informational metadata.
- The final `install` reuses the stored Git package without another Git clone
  or package build. Existing runtime selection may also be reused.

The selected [ItsDangerous tag metadata](https://github.com/pallets/itsdangerous/blob/2.2.0/pyproject.toml)
declares version 2.2.0 and a Flit build backend. This exercises a normal
installable Git dependency without adding a project-specific code path.

## Recorded result

Tested the uncommitted Git-source implementation based on NodePhell commit
`39b2598e22066cd70c512e8b6529a9739bb5892a`. The returned terminal output showed:

```text
Reusing managed CPython 3.12.15 runtime
Installed 1 release into the shared store.
2.2.0
{'type': 'git', 'url': 'https://github.com/pallets/itsdangerous.git', 'commit-id': '096c8d42545d3b68ea21a4f890fb2b2d8979c0bd', 'requested-revision': '2.2.0'}
All exact releases are already available.
```

The lock used `nodephell.lock.toml` because it also recorded the managed runtime.
Personal checkout paths are omitted from this excerpt. The signing assertion
completed without an error, and the final installation reported all exact
releases already available.

This confirms the HTTPS tag-to-commit locking, build, application execution,
and stored-release reuse path. The extended checks below also passed on
2026-11-30. Keep the smoke projects for inspection.

The source model follows [pip's VCS URL syntax](https://pip.pypa.io/en/stable/topics/vcs-support/)
and the standard [`packages.vcs` lock fields](https://packaging.python.org/en/latest/specifications/pylock-toml/#packages-vcs).

## Extended integration checks

From the NodePhell checkout, run:

```sh
/usr/bin/python3 tests/manual_git_sources.py
```

The runner checks disk space and retains its fixtures and `results.log` under
`~/nodephell-git-validation-*`. It uses the real shared store and may download
setuptools for the small source fixtures. CPython 3.12 is selected through the
normal workflow; the managed runtime from the first smoke test can be reused.

The controlled fixture uses a process-local Git URL rewrite from a unique
HTTPS-shaped origin to a local Git repository. This permits real pip/Git builds
while moving a branch without creating or modifying a remote repository. It
does not test TLS transport; the separate ItsDangerous HTTPS smoke test covers
an actual HTTPS origin. The SSH case clones ItsDangerous from GitHub using the
existing SSH configuration. It defaults to noninteractive SSH authentication.

Expected results are five final `PASS` lines:

1. Moving `main` leaves install and unchanged sync pinned to the first commit.
2. Explicit update follows `main`; installation supplies the newly locked
   commit. Version 1.0 builds from both commits remain separate with the old
   files retained.
3. A package in `packages/nested` builds, imports, locks its subdirectory, and
   reuses its stored build.
4. GitHub SSH authentication, commit locking, signing/verification, and reuse
   succeed.
5. All requested checks complete successfully.

Run only `--case fixture` or `--case ssh` to isolate a failure. The SSH test
requires an authorized GitHub SSH key and an established host-key configuration;
the runner does not change either. No runtime or package entries are deleted
automatically.

### Recorded extended result

Confirmed all five checks passed on 2026-11-30 using managed CPython 3.12.15.
The controlled repository moved `main` from
`d7a55b762bb57b3f265ff75feab88580c33c337b` to
`27784864cae11159d73f543d6892f5b1ca4b653e`, with the package version unchanged
at `1.0`. Install and unchanged sync retained the first commit and its behavior.
Update selected the second commit; install supplied its build. Import assertions
confirmed the changed behavior, separate module paths, and retained old files.

The nested package built and imported from `packages/nested`, recorded that
subdirectory in the lock, and reused its installation. The SSH case installed
ItsDangerous 2.2.0 from GitHub at commit
`096c8d42545d3b68ea21a4f890fb2b2d8979c0bd`, passed signing and verification,
and reused the stored release.

Sanitized output excerpt:

```text
PASS: moving main leaves install and unchanged sync pinned to the old commit
PASS: update follows main; both commits keep separate builds at version 1.0
PASS: repository subdirectory builds, imports, locks, and reuses successfully
PASS: SSH authentication, commit locking, application execution, and reuse
PASS: all requested Git integration checks completed
```

These results cover real pip/Git builds and source selection. Branch movement
and subdirectory selection used the local transport fixture described above;
HTTPS and SSH transport were tested separately against GitHub. They do not
establish behavior for every Git hosting service, build backend, or native
dependency. The upstream ItsDangerous test suite was not run.
