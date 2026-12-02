<!-- SPDX-License-Identifier: GPL-3.0-only -->

# Find and share working configurations

Native catalogue support is work in progress on `main`, beyond the 0.3.0
release. See the [development checkpoint](development-status.md) for the
handoff, remaining validation, and publication status.

If someone has already worked out a project's dependencies, you can use that
configuration instead of starting from scratch. From your project directory:

```sh
nodephell catalogue
```

The browser groups configurations by project, then version and use case. Arrow
keys change pages, letters jump through names, and `/` opens a search prompt.
Type a number and press Enter to select; Enter alone goes back. Choose **Read
instructions** before importing a configuration with extra setup steps.

Suggestions use the checkout's Git remote, project name, declared version, and
commit. A matching upstream identifies the project; it doesn't prove that the
current revision was tested. Only explicitly recorded versions and commits are
labelled as tested. A version directory names the earliest validated release,
not a promised compatibility range. Different GPU profiles remain separate
choices; NodePhell does not guess which accelerator configuration you want.

Project matching and search run locally. The catalogue host serves static
files; NodePhell does not send it your project metadata to obtain suggestions.

## Import a configuration

For a known configuration, skip browsing:

```sh
nodephell catalogue import ace-step/1.5.0/linux-x86_64-rocm64 --project /path/to/ACE-Step-1.5
```

NodePhell first shows the destination plan using the catalogue and your existing
files. It asks whether to download any uncached files and import them, or to
import from the local collection/cache when no download is needed.

If originals would be overwritten or removed, it then asks **Back up the
original files first? [Y/n]**. No backup question or backup directory is needed
when all files are new or unchanged. Requested backups are saved before
retrieving configuration files. Only then are the new files retrieved, checked
against the catalogue hashes, validated, and written into the project.

Differing existing files stop a direct command unless you add `--replace`.
Use `--backup` or `--no-backup` to specify that choice without a backup prompt.
`--yes` accepts the displayed import plan for scripting and defaults to keeping
backups if originals would change; add `--no-backup` to decline them explicitly.
Replacement still requires `--replace`. The browser shows the same two
decisions separately.

Requested backups and their import record are retained under the target's
`.nodephell/catalogue-backups/`. If a write fails, the import restores changes
already made, even when persistent backups were declined. An incoming lock
replaces an existing lock with the other
supported filename only when replacement is authorized; both aren't left in
the project as ambiguous alternatives.

An import copies dependency declarations, locks, and explicitly listed support
files. It leaves other upstream files alone, doesn't merge TOML documents,
and doesn't overwrite the project's README with the configuration's README.
Scripts are copied when declared, but never executed. Review the instructions
and retain third-party licenses supplied with support files.

Some profiles include requirements files that come from the upstream checkout.
Import checks that those inputs are available before changing files. For
example, ACE-Step keeps its own `pyproject.toml` and
`requirements-rocm-linux.txt`; the collection supplies the additional profile
and lock. Operating-system dependencies and model downloads remain separate.

The command prints the next step. When the supplied lock matches the current
dependency inputs, run `nodephell install` to preserve its exact selection. If
it differs, use the recorded checkout to reproduce that configuration, or
deliberately run `nodephell sync` to resolve the current checkout again. Import
never rewrites a lock fingerprint to pretend different inputs are equivalent.

Configurations can name a dependency directory inside an upstream checkout.
PCB Timelapse uses `pcb_timelapse/`, beside `render.py`. Import finds the Git
checkout root and uses that directory. For an installed plugin outside its
checkout, select its actual dependency directory explicitly:

```sh
nodephell catalogue import pcb-timelapse/1.0.0/linux-x86_64 --project /path/to/installed/plugin --in-place
```

## Search, repositories, and caching

```sh
nodephell catalogue search "ace-step rocm72"
nodephell catalogue browse --repository /path/to/NodePhell-Lockfiles
nodephell catalogue search --repository https://example.org/configurations
nodephell catalogue source /path/to/NodePhell-Lockfiles
nodephell catalogue source
```

`source LOCATION` sets the default; `source` displays it. `--repository`
overrides it for one command. The initial default is the static contents of
NodePhell-Lockfiles on GitHub. Other HTTPS hosts, mirrors, and local collection
directories use the same format; no GitHub API or account is required.

Remote catalogues are reused for 24 hours. `--refresh` revalidates immediately,
using ETag or Last-Modified when available. If retrieval fails, an existing
valid catalogue remains usable and is labelled as stale. `--offline` prevents
network requests and requires the needed catalogue and files to be cached.
Individual files are cached by SHA-256 under `~/.python/catalogue/objects/`.
Missing or damaged objects can be fetched again; damaged data is never imported.
The source setting and catalogue caches also live under `~/.python/catalogue/`.

The published collection contains configurations tested by their contributors.
There is no separate validation-status flag. Hashes detect changed or damaged
files relative to the catalogue; contributors remain responsible for testing
application use and describing any additional steps.

`init` and `discover` suggest relevant shared configurations when a local or
cached catalogue is already available. These hints do not add network requests
to ordinary initialization or dependency discovery. Browse explicitly when you
want to retrieve the shared catalogue for the first time.

## Export a contribution

After getting a project working, export it from its dependency directory:

```sh
nodephell catalogue export /path/to/NodePhell-Lockfiles
```

NodePhell generates the descriptor, README, and catalogue. It reads the upstream
URL from Git's origin or standard project URLs; an exact Git tag takes priority
over a declared version. In a Git checkout, an untracked, locally generated
`pyproject.toml` version is not treated as an upstream release. If no version
is known, the directory is labelled `unversioned` and the Git revision identifies
the source instead.

The dependency directory is derived relative to the checkout root. Platform
metadata comes from the locked runtime when available, otherwise the current
host. Selected requirements and constraints are collected automatically.
The base commit and tracked local changes are recorded. A modified checkout
isn't silently labelled as an unchanged tested commit. No application is run
by export; contribute the configuration after checking the application works.

Defaults can be overridden explicitly:

```sh
nodephell catalogue export /path/to/NodePhell-Lockfiles \
  --project /path/to/project \
  --project-name example --version 1.0.0 --configuration linux-x86_64
```

Export creates `projects/example/1.0.0/linux-x86_64/` with a README, descriptor,
the project declaration, an existing lock, and the selected requirements-file
closure, including nested requirements and constraints. It does not resolve
dependencies, install packages, upload files, or create a pull request.
Existing contribution directories are never replaced. The command also
regenerates `catalogue.json`, so a normal export doesn't require hand-editing
metadata or remembering a second index-generation command.

Each export also generates `contribution-review.json` and
`contribution-review.md` beside the README. They gather the configuration
metadata, a manifest with file hashes, exact dependency sources, and items
needing verification or inspection. Read the Markdown report before sharing
the directory; the JSON carries the same evidence for automated processing.

This inventory is prepared offline for the exported configuration only. It
does not contact PyPI, read approval policies or cached verification receipts,
install anything, or change dependency selections. PyPI-hosted artifacts are
marked as awaiting verification; external sources and support code are flagged
for inspection. Reports are not installed into projects or listed as dependency
inputs in the catalogue. They are contributor-supplied information, never
maintainer approval. Maintainers regenerate `catalogue audit` with a trusted
policy rather than trusting a submitted report.

The files can accompany a contribution to an upstream project as well as this
collection. No hosting account is needed to export, and no upload or pull
request is created automatically.

Use `--omit-project` when upstream already supplies the declaration. Add
`--include relative/file` for deliberate support files such as a launcher and
its license. `--target-directory` records a dependency subdirectory.
Configurations depending on locked local source projects or adapter code need
a separately prepared contribution; export does not copy arbitrary project
source trees. With `--omit-project`, unused local source declarations in the
upstream metadata do not prevent exporting an otherwise standalone profile.

Use `--notes "Describe any extra steps"` for information that Git and dependency
metadata cannot establish. `--tested-version VERSION` can record additional
versions you actually exercised. Generating a lock alone does not establish
application compatibility. Export rejects
obvious personal absolute paths and embedded HTTP credentials; it is not a
complete secret scanner. Preserve appropriate licenses for upstream materials.

### Project-supplied recipes

A project can supply `nodephell-share.toml` alongside its dependency metadata,
or you can select a formatted file with `--metadata FILE`. It uses the same
fields as a collection descriptor. Git and lock data fill omitted facts;
explicit recipe values take precedence over inferred defaults. CLI options
can override those values for a particular export.

For example, a recipe for a GPU profile can supply the configuration name,
external prerequisites, and the exact files to share:

```toml
schema-version = 1
summary = "Linux GPU dependency profile"
notes = "Install compatible GPU drivers before launching the application."

[collection]
project-name = "example"
configuration = "linux-x86_64-gpu"

[files]
"requirements-gpu.txt" = "requirements-gpu.txt"
"nodephell.lock.toml" = "nodephell.lock.toml"
```

An explicit files table selects the contribution's files instead of the default
automatic selection, so an existing upstream `pyproject.toml` can remain upstream.
Each key is a filename inside the contribution; its value identifies the
corresponding file in the project and the destination used during import.
`--include` can add deliberate extra files. An optional `[collection]` table
also accepts `version` for the contribution directory label. These identity
hints are for export; the generated directory records the resulting identity.

## Collection format and publication

Keep the existing layout:

```text
projects/project-name/earliest-tested-version/configuration/
    README.md
    configuration.toml
    pyproject.toml                   # when needed
    nodephell.lock.toml              # or pylock.toml, when supplied
    requirements-profile.txt        # when needed
```

`configuration.toml` provides facts that can't reliably be inferred from prose:

```toml
schema-version = 1
upstream = "https://example.org/owner/project"
summary = "Linux CPU configuration"
target-directory = ""
tested-versions = ["1.0.0", "1.2.0"]
tested-commits = ["0123456789012345678901234567890123456789"]
platforms = ["linux-x86_64"]
notes = "Application workflow and external prerequisites are described in README.md."

[files]
"pyproject.toml" = "pyproject.toml"
"nodephell.lock.toml" = "nodephell.lock.toml"
```

The files table maps source names inside this configuration to project-relative
destinations. It explicitly lists support scripts and licenses if needed. The
README is available in the browser and isn't installed unless explicitly mapped.
Paths must stay inside the configuration or target, without hidden or parent
segments. Symlinked inputs and destinations are rejected.

Without a descriptor, a local collection can still be scanned by directory
layout. Standard dependency files are included, but upstream identity and tested
compatibility remain unknown; support scripts are not inferred automatically.
Published contributions must have complete generated or supplied descriptors.

After adding or changing contributions, generate the static catalogue:

```sh
nodephell catalogue build /path/to/NodePhell-Lockfiles
```

Commit `catalogue.json` alongside the configurations. Generation is deterministic
and records each entry's identity, tested metadata, file sizes, executable flags,
and SHA-256 hashes. Any static HTTPS host can serve that directory tree. A local
clone is scanned directly, so local changes are available without regenerating
its published index first.

The default remote requires a published `catalogue.json`. Local clones remain
available with `--repository`; the development checkpoint tracks live remote
verification separately from local checks.

## Automated publication checks

```sh
nodephell catalogue check /path/to/NodePhell-Lockfiles
```

This read-only check requires a descriptor for every contribution and checks
required metadata, revision formats, declared files, dependency TOML and lock
identities, platform consistency with a locked runtime, and index freshness.
Missing or stale data produces an actionable error for the contributor to fix.
`catalogue build` uses the same strict checks before writing a published index.

The collection includes a GitHub Actions workflow that runs this command for
pull requests and pushes. It uses system Python and the NodePhell source, with
no package installations or execution of contributed applications or scripts.
The same command works with another CI provider. Make that CI job a required
repository check if merges must be prevented on failure.

This automates data checks; it doesn't turn the collection maintainer into the
tester of every project. Contributors test their application workflows before
submitting. Notes and prerequisites can come from the project's recipe instead
of being reconstructed from README prose.

## Checks and a first local run

Before publishing contributions, also run `nodephell catalogue audit` with a
trusted `source-policy.toml`. The [source-review guide](source-review.md)
explains the origin report, exact approvals, offline behavior, and mandatory
human review. Structural checks alone do not approve dependency sources.

The 303-test suite passes, including 33 catalogue tests covering deterministic
generation, matching, hash verification, HTTP cache behavior, offline use,
damaged-cache recovery, confirmation before retrieval, original backups before
retrieval, optional backups, rollback, and requirements-file
closures. Export/import was also exercised with JPG_to_PDF's actual metadata
and lock; its dependency fingerprint still matches after transfer. The existing
three contributed configurations generate a deterministic catalogue.
Automatic export of JPG_to_PDF also generated complete metadata and an index
without handwritten fields, and passed the publication check.

Remote cache unit tests use mocked HTTP responses. A live manual run on
2026-12-02 also passed published-index retrieval, conditional refresh, verified
file caching, offline imports, cancellation, and optional backup checks. The earlier
application validation attached to each contributed configuration remains
distinct from testing the new browser and importer.
The first hosted catalogue check passed, and a direct read confirmed that the
published index lists all three entries. See [published catalogue validation](catalogue-validation.md)
for the hosted result, recorded live transfer results, and repeatable runner.
Interactive new-file and original-backup prompts have also passed manual
review. The imported PCB Timelapse configuration also reused all 13 exact
releases and started its 1.3.0 renderer through `render.py --help`. No new full
video render was performed.

To try the new interface before publishing, from the NodePhell checkout run:

```sh
./bin/nodephell catalogue browse --repository /path/to/NodePhell-Lockfiles
```

Choose a project, version, and configuration, then **Read instructions**.
Enter returns without importing. A first import can be tried in a disposable
copy of a project with its required upstream files present. Review the preview
and confirm only the files you intend to replace. Return any errors before
using installation commands that download large dependencies.
