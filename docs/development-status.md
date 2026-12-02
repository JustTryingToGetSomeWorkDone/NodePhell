<!-- SPDX-License-Identifier: GPL-3.0-only -->

# Development checkpoint — 2026-11-30

Git dependency support and native shared-configuration support are being pushed
as an unreleased checkpoint. Keep both in the source tree. The version remains
**0.3.0**; do not move existing release tags or publish a new release for this
checkpoint. Repository support is still work in progress and needs continued
testing and usability review before the next release.

This document is the handoff for continuing work on another machine. It records
the current decisions and evidence rather than assuming the conversation is
available there.

## Published checkpoint — 2026-12-02

The implementation and export packets were pushed as `861bcbd`. The collection
policy/workflow was pushed as `81c9203`, followed by reporting fix `b794bf9`.
All 324 unit tests passed before publication; the actual export command also
generated the packet and catalogue successfully for PCB Timelapse. No new
release or tag was created, and working application profiles were preserved.

The [verified hosted run](https://github.com/JustTryingToGetSomeWorkDone/NodePhell-Lockfiles/actions/runs/46810777689)
passed all checkout steps and catalogue validation. Its public check annotation
confirms **127 verified-pypi** and **27 needs-review** findings. The source audit
exited 2 and the overall job is therefore red for the unresolved review queue.
Report publication succeeded. Missing reports now fail explicitly instead of
silently succeeding; the local smoke check covered both cases.

This validates the hosted push workflow, not a live pull-request attack test.
The trusted-policy unit test verifies that contribution-supplied approvals are
ignored when a trusted policy is selected, and the PR workflow expression
selects the base revision. No source approvals were granted. Do not repair
upstream dependency chains or automatically approve findings to make CI green.

Merge-rule configuration remains unapplied: public GitHub metadata reports
`main` is unprotected, and this session has SSH push access but no authenticated
GitHub settings access. A GitHub plugin was offered but is not confirmed
connected. Use an authenticated integration or follow the collection's
[merge-rule checklist](https://github.com/JustTryingToGetSomeWorkDone/NodePhell-Lockfiles/blob/main/docs/source-review.md#merge-rule-settings).
Automatic submission and a new release remain future work.

## Repositories and publication order

### Local source-review work — 2026-12-02

`catalogue audit` now prepares source-origin reports without installing or
executing submitted code. Exact approvals come from a maintainer-controlled
policy. PyPI artifacts must match official release metadata; external sources,
Git builds, support files, and retained upstream inputs remain review items.
Every contribution still needs human review. This is collection publication
policy, not a restriction on private projects. Automatic PR submission remains
future work. See [source review](source-review.md).

All 319 unit tests pass, including 16 source-review tests. The offline audit of
the three existing configurations produced 22 needs-review findings and 127
verification-pending findings with no fresh PyPI receipts. No approvals were
granted. The subsequent live metadata audit verified all 127 PyPI artifacts
and returned 27 needs-review findings: the original 22 plus advisory reports
for five pinned package versions. No pending verifications or rejected sources
were reported. Advisory applicability and external sources remain unreviewed;
the updated hosted result is recorded in the published checkpoint above.
See the [live results](source-review.md#live-source-audit--2026-12-02).
The collection workflow uses the base revision's policy to prevent
self-approval; CODEOWNERS requires repository rules to enforce owner review.
The initial empty policy will block unresolved external sources, including
existing ones, until reviewed. Publish the NodePhell implementation before the
collection workflow. Publication was authorized on 2026-12-02; no new release
or tag is part of this checkpoint.

Resume with a metadata-only audit from the NodePhell checkout:

```sh
./bin/nodephell catalogue check /path/to/NodePhell-Lockfiles
./bin/nodephell catalogue audit /path/to/NodePhell-Lockfiles \
  --report /tmp/source-review.json --markdown /tmp/source-review.md
```

Expected: structural checks pass; audit exits 2 until outstanding sources are
reviewed. This fetches only PyPI metadata, not dependency packages or models.

- [NodePhell](https://github.com/JustTryingToGetSomeWorkDone/NodePhell), `main`:
  Git sources, catalogue implementation, tests, and documentation.
- [NodePhell-Lockfiles](https://github.com/JustTryingToGetSomeWorkDone/NodePhell-Lockfiles),
  `main`: three configuration descriptors, generated `catalogue.json`, updated
  instructions, and a lightweight catalogue-check workflow.

Push NodePhell first. The collection's CI checks out NodePhell `main` and uses
its new catalogue command. The collection's static catalogue must be published
before the default remote browser can retrieve it. Publishing these commits
does not mean the feature has been released or that its live HTTP workflow has
been fully verified.

## Git support: validated baseline

Standard named direct references in project metadata and requirements files
support `git+https` and `git+ssh`, requested branches/tags/commits, and repository
subdirectories. Resolution locks a full commit ID in `[packages.vcs]`.
Installation uses that commit and checks pip's installed source origin.

Repository URL, commit, subdirectory, Python version line, and ABI distinguish
stored builds. An ordinary installed package with the same name and version
does not satisfy a Git pin. Existing archive paths remain supported. Git builds
participate in integrity checks, project references, and cleanup.

Live checks passed on CPython 3.12.15:

- ItsDangerous 2.2.0 from HTTPS and GitHub SSH; signing/verification and reuse.
- Moving a fixture's `main` leaves install and unchanged sync on the old commit.
- `update` selects the new commit; a subsequent **`install` is required**.
- Two commits declaring version 1.0 keep separate builds; old files remain.
- A real pip/Git build from `packages/nested` imports and reuses correctly.

The branch/subdirectory fixtures use a process-local Git URL rewrite to a local
repository. Actual HTTPS and SSH transport were tested separately against
GitHub. No global Git configuration or remote branches were changed.
See [Git validation](git-dependency-validation.md) and
`tests/manual_git_sources.py`. Another full run is not necessary just to resume
catalogue development. Tool-specific uv/Poetry Git tables, editable Git sources,
other VCS types, HTTP, and local-file dependency URLs remain unsupported.

## Catalogue: implemented, still WIP

`nodephell catalogue` supports browse/search/import/export/build/check/source.
The browser reuses package management's colors, numbered pages, arrow keys, and
letter jumps, and adds `/` search. Entries are grouped by project, version
directory, and configuration. Local Git identity and project metadata supply
suggestions; hardware profiles remain explicit choices.

Collections use the existing `projects/project/version/configuration/` layout.
`configuration.toml` records metadata and source-to-destination file mappings.
The generated JSON catalogue contains file identities for individual static
HTTPS retrieval. Alternative HTTPS sources and local clones are supported.
Index caches use a 24-hour lifetime and conditional requests; files are cached
by SHA-256. Offline operation and recovery from damaged caches have unit tests.
`init` and `discover` use local/cached hints without adding network requests.

Accepted import behavior:

1. Show the planned destinations before retrieving configuration payloads.
2. Confirm retrieval/import. Local collections are described as local imports,
   rather than pretending to download their files.
3. Only if originals would change, ask whether to back up those originals.
4. Save requested backups **before** retrieving new files.
5. Retrieve, verify, validate, and apply files; write failures restore old files.

New-file imports have no unnecessary backup question or directory. Unchanged
files are kept. `--replace` authorizes conflicts in a direct import command;
`--backup`/`--no-backup` choose persistent backups. `--yes` defaults to backups
for changed originals unless explicitly declined. Import never runs scripts or
installs packages, and does not rewrite fingerprints to hide input mismatches.

Run catalogue imports from the target project's directory, or use `--project`.
PCB Timelapse targets `pcb_timelapse/` inside its checkout. `--in-place` supports
an installed plugin's actual dependency directory. Missing destinations explain
these choices and show the expected path and detected project root.

## Metadata and contributor responsibilities

Metadata must not depend on an LLM or someone maintaining prose by hand.
Normal `catalogue export` derives Git origin/project URL, revision, dependency
subdirectory, locked runtime platform, and dependency inputs, generates its
descriptor and README, and updates the catalogue automatically.

`nodephell-share.toml` in the source project, or `--metadata FILE`, supplies
non-inferable details using the same descriptor format. It can define file
selection, prerequisites, profile names, and `[collection]` identity hints.
CLI overrides remain available. Generated descriptions can be simple; no AI
service is involved. A modified checkout records its base commit and changed
tracked paths separately. A locally generated untracked project version is not
silently presented as an upstream release.

**Presence in the published collection means the contributor tested the
configuration. There is no separate validation-status flag.** Contributors
are responsible for application testing; the collection maintainer is not
expected to personally validate every program. Notes describe additional
steps, rather than creating another certification system.

`catalogue build` and read-only `catalogue check` enforce complete publication
metadata, revision formats, declared files, TOML/lock identities, runtime
platform consistency, and index freshness. The collection's CI runs the check
without installing dependencies or executing contributed code. A repository
owner must configure it as required if failed checks should prevent merges.

## Evidence at this checkpoint

- **303 unit tests pass**, including 13 Git-source and 33 catalogue tests.
- All three existing collection entries pass strict publication checking.
- JPG_to_PDF's real declaration and lock exported/imported in temporary
  directories with the original dependency fingerprint still matching.
- A subsequent automatic JPG_to_PDF export generated complete metadata and
  an index without handwritten fields, and passed `catalogue check`.
- Interactive catalogue testing exposed destination and confirmation wording
  problems; those were corrected and received targeted regression coverage.
- Live published-index retrieval, conditional refresh, individual file caching,
  offline imports, cancellation, and optional backup behavior passed on
  2026-12-02 using the manual catalogue runner.
- The first [hosted catalogue check](https://github.com/JustTryingToGetSomeWorkDone/NodePhell-Lockfiles/actions/runs/46384451072)
  passed for collection commit `e5a19184ec996e0ab76841114bbfa5778295d436`.
  This was verified on 2026-12-02, along with a direct read of the published
  three-entry index. The subsequent manual run also verified native transfer
  and cache behavior; see the follow-up below.

### Follow-up — 2026-12-02

Added `tests/manual_catalogue.py` for live index, refresh, individual retrieval,
cache reuse, offline imports, cancellation, and optional original backups in
disposable projects. Confirmed the full run passed, including conditional HTTP
revalidation, cache-only imports, and requested backups before actual downloads.
No runtimes or dependency packages were installed.
Also confirmed the interactive new-file browser import: one import question,
no backup question, a printed installation next step, and return to the project
browser. No installation command was executed.
The original-backup browser case also passed: an unchanged lock was kept,
the differing declaration was identified as an original, and Enter accepted
the separate backup question's default yes before import. It then returned to
browsing with a printed installation next step, without executing it.
Then copied the unchanged PCB Timelapse 1.3.0 renderer into the imported
disposable project. Installation reused all 13 exact releases on CPython
3.12.15, and `nodephell run render.py --help` printed renderer help without
import errors. One existing package command was preserved with a warning.
No new full video render was performed.
See [published catalogue validation](catalogue-validation.md) for commands and
the completed hosted and transfer checks and remaining usability checks.

## Resume work

Pull both repositories, then from the NodePhell source checkout:

```sh
./bin/nodephell catalogue check /path/to/NodePhell-Lockfiles
./bin/nodephell catalogue search --refresh --repository https://raw.githubusercontent.com/JustTryingToGetSomeWorkDone/NodePhell-Lockfiles/main
./bin/nodephell catalogue browse --project /path/to/target/project --repository /path/to/NodePhell-Lockfiles
```

The first command should pass for three configurations. The remote search
should list both ACE-Step profiles and PCB Timelapse after publication. An
explicit repository URL avoids accidentally testing a previously configured
local default. Use a disposable project copy for import/backup checks. Do not
download ACE-Step's large dependencies merely to test catalogue file transfer.

Next checks and review:

- Interactive new-file and original-backup flows have passed, along with live
  transfer, refresh, cache, offline, and backup checks. Continue usability review
  as real projects expose further issues.
- Continue reviewing import prompts, target selection, and export/recipe
  ergonomics with real projects. Preserve the accepted behavior above.
- Imported PCB Timelapse renderer startup has passed. Keep it distinct from
  the earlier full KiCad-driven rendering evidence; broaden application checks
  only when a concrete compatibility concern calls for them.
- Export currently refuses an existing contribution directory; automatic
  updates to an existing entry and pull-request submission are not implemented.
- Update validation docs as evidence arrives, then choose a new version and
  release only when repository support is ready and explicitly authorized.

Installation remains source-checkout based. Do not add pipx, virtual-environment
installation, or wheel distribution for NodePhell itself. Dependency wheels are
still valid package artifacts. Keep shared documentation free of personal
absolute paths, and use direct wording such as “Confirmed” for recorded results.
Run lightweight checks autonomously;
delegate full integration runs, large downloads, provisioning, and long builds
to the developer with exact commands. Do not add explicit Greptile triggers.

## ACE-Step advisory inspection — 2026-12-02

The five package-level findings group 62 distinct advisory identities after
alias merging. A static review records platform-specific conditions and
remaining uncertainties, with no approvals granted. Gradio 6.2.0 excludes
fixed Pillow/Starlette versions, and ACE-Step caps Transformers below the
reported fixes. Latest Transformers also conflicts with the locked Diffusers
Hub requirement. A concrete metadata-only candidate and all advisory IDs are
recorded in the [review](https://github.com/JustTryingToGetSomeWorkDone/NodePhell-Lockfiles/blob/main/docs/reviews/ace-step-advisories-2026-12-02.md).
Existing locks and application files remain unchanged. The subsequent scope
decision is to preserve the confirmed working profiles and stop investigating
ACE-Step dependency migration. NodePhell gathers and reports source evidence;
maintaining upstream dependency chains is not part of this work. Do not resume
the proposed compatibility experiment without a new request.

## Offline export review packet — 2026-12-02

Export now generates `contribution-review.json` and `contribution-review.md`
automatically, inside the same atomic staging area as the contribution. These
contain project metadata, file hashes, source identities, and review findings
for the single exported configuration. No online lookup, cached verification,
or approval policy is consulted. The reports are contributor evidence; CI must
regenerate verification using its trusted policy. They are not imported as
dependency files. Failed report generation leaves no partial contribution.

All 324 unit tests pass, including five new export checks for offline operation,
scope, policy independence, hashes, unchanged locks, report exclusion on import,
atomic failure, reserved names, and exact Git/support-file identities. Existing
source-audit tests still pass after sharing inspection code with export.
Lightweight exports of the existing JPG_to_PDF and PCB Timelapse metadata also
passed catalogue checks in a temporary collection. Each packet includes four
manifest entries; PyPI verification remains pending for one and thirteen
artifacts respectively. Original project metadata and locks were unchanged;
no packages were downloaded or installed, and no application was rerun.
Publication of this checkpoint was authorized on 2026-12-02. The 324 tests
passed again before publication, and the actual export command generated the
packet and catalogue successfully for PCB Timelapse. No new release or tag is
authorized. Automatic PR submission remains future work. No upstream dependency
migrations are planned. GitHub merge-rule configuration requires authenticated
account access; SSH push access alone cannot change those settings.
