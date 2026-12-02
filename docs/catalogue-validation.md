<!-- SPDX-License-Identifier: GPL-3.0-only -->

# Published catalogue validation

On 2026-12-02, the first hosted
[catalogue-check workflow](https://github.com/JustTryingToGetSomeWorkDone/NodePhell-Lockfiles/actions/runs/46384451072)
was confirmed completed successfully for collection commit
`e5a19184ec996e0ab76841114bbfa5778295d436`. That run was triggered on
2026-11-30 after publication of the WIP checkpoint.

A direct HTTPS read of the published index also succeeded and listed:

- `ace-step/1.5.0/linux-x86_64-rocm64`
- `ace-step/1.5.0/linux-x86_64-rocm72`
- `pcb-timelapse/1.0.0/linux-x86_64`

These checks establish that the hosted data check passed and the static index
is accessible. The live transfer runner also passed on 2026-12-02, as recorded
below.

## Recorded live result — 2026-12-02

Confirmed `tests/manual_catalogue.py --local-collection ...` completed all its
checks using the published collection and disposable directories. The NodePhell
implementation was based on commit `9a764da`, with the new runner added locally;
the collection snapshot was `e5a1918`.

The published three-entry index matched the checked local catalogue. A repeated
ordinary lookup made no HTTP request. Explicit refresh sent `If-None-Match`,
and the server confirmed the cached catalogue was unchanged. PCB Timelapse's
lock, declaration, and README downloaded individually and were then reused
from the verified object cache.

Offline import retained the declaration/lock fingerprint and original project
README, without creating a backup directory for new files. Cancellation fetched
no payload. Requested originals were saved before actual live downloads using
a fresh isolated cache. Declining backups imported successfully without a backup
folder, and a subsequent unchanged import required neither retrieval nor a
backup decision. Offline lookup with an empty cache failed without HTTP.

Sanitized output excerpt:

```text
Refresh result: cached catalogue (server confirmed unchanged)
PASS: offline import preserved the lock and README, with no backup prompt or folder
PASS: requested originals were backed up before live payload downloads
PASS: backup decline imported the files without creating backups
PASS: unchanged originals required neither retrieval nor backups
PASS: offline lookup correctly rejected a missing cache without HTTP
PASS: all requested catalogue checks completed
```

No Python runtime, dependency package, application model, or existing project
was installed or changed by these checks. Interactive new-file and original-backup
flows were also confirmed separately, as recorded below. Renderer startup
after import also passed; a new full video render was not performed.

## Interactive new-file import — 2026-12-02

Confirmed browser selection of PCB Timelapse, version directory 1.0.0, and the
Linux x86-64 configuration against the disposable cancelled-import fixture.
The plan showed two new files. Answering yes to the single download/import
question imported both files without a backup question. The command printed
`nodephell install` as the next step, did not run it, and returned to the project
browser. No scripts or packages were installed. Fixture paths are omitted.

## Interactive original-backup import — 2026-12-02

Confirmed a second browser import with a disposable original `pyproject.toml`.
The plan kept the unchanged lock and labelled the declaration as an original
to replace. After confirming import, the separate backup question appeared.
Enter accepted its default yes. The original was backed up before import,
and the command printed its installation next step and returned to browsing.
No script or package installation ran. The original-backup question was absent
in the earlier new-file case and present only when an original would change.

## Renderer startup after import — 2026-12-02

Copied only `render.py` from PCB Timelapse 1.3.0 at
`ea33c06fbe86d4d3dd1ff780fd65ab6990f54e5d` into the disposable imported project,
preserving the catalogue-supplied declaration and lock. The copied renderer
was verified byte-identical to the unchanged source-checkout file.

From that dependency directory, confirmed:

```sh
nodephell install
nodephell run render.py --help
```

Installation reported all exact releases already available and selected managed
CPython 3.12.15. All 13 locked package releases were reused. The renderer printed
its argument help without dependency import errors. Installation preserved one
existing package command and reported that decision as a warning; it did not
prevent renderer startup through `nodephell run`.

This confirms published configuration retrieval, import, exact-release reuse,
and renderer startup for the recorded path. It does not repeat the earlier
KiCad-driven video-rendering test or establish compatibility with other
platforms or project revisions. Personal and temporary absolute paths are
omitted.

## Run the transfer checks

From the NodePhell source checkout:

```sh
/usr/bin/python3 tests/manual_catalogue.py --local-collection /path/to/NodePhell-Lockfiles
```

The runner creates disposable projects and isolated caches beneath the system
temporary directory and retains them with `results.log`. It checks free space
first. It retrieves the small published index and PCB Timelapse's configuration
files, not Python interpreters, dependency packages, model weights, or plugin
source. It neither installs packages nor modifies an existing project.

It checks:

- The published index matches the local collection's checked index.
- An ordinary repeated lookup uses its cache without another HTTP request.
- Explicit refresh contacts the server and revalidates or retrieves the index.
- Individual files pass hash checks and are subsequently reused from cache.
- Offline import preserves the declaration/lock fingerprint and project README.
- New-file imports ask no backup question and create no backup directory.
- Cancelled import retrieves no configuration payload.
- Requested originals are backed up before actual live payload downloads.
- Declining persistent backups works, while unchanged files need no retrieval.
- Offline lookup without a cache fails without trying HTTP.

The offline checks explicitly prohibit the collection's HTTP transport in the
test process. They do not disconnect the machine's network. The replacement
check uses a fresh isolated cache to exercise real retrieval after backups.
The local comparison can be omitted by leaving off `--local-collection` when
only the published source is available.

Expect a final `PASS: all requested catalogue checks completed`. Retain the
output and investigate any failure when repeating this check. This runner uses
explicit confirmation callbacks to verify ordering without repeated manual
input. Both the new-file terminal flow and separate original-backup prompt were
checked independently. Application rendering and startup are not exercised by
this runner.

For a subsequent browser review, run from the intended project's checkout:

```sh
nodephell catalogue browse --project /path/to/target/project
```

Use a disposable copy for an actual import. Keep catalogue validation separate
from any later `nodephell install` or application test. Existing Git dependency
tests and earlier application evidence remain recorded in their own documents.
