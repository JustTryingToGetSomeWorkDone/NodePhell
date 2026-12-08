<!-- SPDX-License-Identifier: GPL-3.0-only -->

![NodePhell](assets/nodephell-banner.png)

# NodePhell

**Use Python without virtual environments.**

NodePhell keeps the Python versions and packages your projects need in one
shared store. Each project still gets the exact versions in its lockfile, and
projects that need the same build can share it. Set up a project once, then run
Python as usual. There’s nothing to activate.

## Get started

You'll need Git and Python 3.11 or newer to run NodePhell. Your projects can
use a different version of Python.

```sh
git clone https://github.com/JustTryingToGetSomeWorkDone/NodePhell.git
cd NodePhell
./bin/nodephell launcher install
nodephell --version
```

Keep the checkout because the installed commands run from it. If your shell
can't find the launcher or picks a different Python, see the
[launcher setup guide](docs/user-guide.md#install-the-launchers).

## Run a project

Open a terminal in the project's folder. If it has a `pyproject.toml`, try:

```sh
nodephell sync
python app.py
```

`sync` works out which Python and packages the project needs, writes a lock
when needed, and installs anything missing. Use the project's actual start
command in place of `python app.py`. Next time, just run that command again.

## Commands at a glance

### Start here

| Command | What it does |
| --- | --- |
| [`nodephell launcher install`](docs/user-guide.md#install-the-launchers) | Install the NodePhell and Python launchers. |
| [`nodephell sync`](docs/user-guide.md#initialize-and-synchronize) | Set up a project from its dependency declarations, such as a `pyproject.toml`. |
| [`nodephell install`](docs/user-guide.md#lock-install-and-update) | Install or reuse the exact versions in an existing lock. |

### When a project needs more setup

| Command | What it does |
| --- | --- |
| [`nodephell init`](docs/user-guide.md#initialize-and-synchronize) | Set up a new project's Python and dependency declarations. |
| [`nodephell discover`](docs/user-guide.md#discover-dependencies-in-an-existing-project) | Scan an existing project's imports and suggest dependencies for you to review. |
| [`nodephell sync --requirements requirements.txt`](docs/user-guide.md#requirements-file-profiles) | Set up a project from a requirements file. Use the filename the project gives you. |
| [`nodephell options`](docs/user-guide.md#select-optional-project-features) | Choose optional features or dependency groups. |
| [`nodephell update`](docs/user-guide.md#lock-install-and-update) | Refresh the locked versions for your next install. |

### Find, share, and troubleshoot

| Command | What it does |
| --- | --- |
| [`nodephell catalogue`](docs/catalogue.md#find-and-share-working-configurations) | Find and import a shared configuration from a public or private collection. |
| [`nodephell catalogue export DIRECTORY`](docs/catalogue.md#export-a-contribution) | Prepare a working configuration to share with a collection or upstream project. |
| [`nodephell troubleshoot`](docs/user-guide.md#troubleshoot-a-failing-project-command) | Check a project when it won't run as expected. |
| [`nodephell manage`](docs/user-guide.md#interactive-management) | Browse installed runtimes and packages, then review what to clean up. |
| [`nodephell --help`](docs/user-guide.md#command-reference) | List commands. Add `--help` to a command for its options. |

## When you need more

- Setup details, supported dependency formats, and the full command reference. [User guide](docs/user-guide.md)
- Browse, share, or host your own collection of working configurations. [Catalogue guide](docs/catalogue.md)
- See how NodePhell supports an application with embedded Python. The reference adapter targets FreeCAD 1.1.3. [FreeCAD adapter](plugins/freecad/README.md)
- See which workflows have been tried on real projects. [Compatibility results](docs/project-compatibility.md)
- See how NodePhell selects interpreters and shares packages. [Architecture](docs/architecture.md)
- See what's new in 0.4.0 and earlier versions. [Release notes](docs/releases/0.4.0.md) · [Changelog](CHANGELOG.md)

Licensed under [GPL-3.0-only](LICENSE).
