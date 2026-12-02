<!-- SPDX-License-Identifier: GPL-3.0-only -->

# Project compatibility evidence

This ledger records real Python projects exercised with NodePhell. Its purpose
is to show which workflows have evidence behind them, preserve the limitations
found during each run, and turn compatibility discoveries into regression
coverage.

An entry applies only to the path that was tested. It is not a guarantee that
every version, optional feature, platform, or application workflow works.

## Evidence levels

- **Development**: a real project exposed a compatibility gap and was used to
  validate the resulting implementation, but some reproduction details were
  not recorded.
- **Recorded**: the upstream revision, platform, Python, NodePhell revision,
  commands, selected options, and outcome are all present here.
- **Automated**: the recorded scenario also has a repeatable integration test
  or fixture in the repository.

Unit tests linked from an entry prove the NodePhell behavior that was retained;
they do not by themselves reproduce the complete upstream project run.

## Shared-configuration source audit — 2026-12-02

Confirmed a live metadata-only source audit of the three published ACE-Step
and PCB Timelapse configurations: 127 artifact origins matched PyPI release
records and 27 findings remained for human review, including five release
advisory reports. No verification-pending or rejected findings were reported.
This validates the audit workflow; it is not another application execution or
an approval of these dependencies. See [source-audit results](source-review.md#live-source-audit--2026-12-02)
for the command, breakdown, and remaining work.

## Project summary

### Offline contribution export — 2026-12-02

Confirmed generation of contribution metadata, JSON/Markdown source inventories,
and file-hash manifests from the existing JPG_to_PDF and PCB Timelapse projects.
Both exports passed catalogue checks in a temporary collection. Their original
metadata and locks stayed unchanged. One and thirteen PyPI artifact origins,
respectively, were deliberately left awaiting verification; export performs no
online lookup. Each report covers only its exported configuration, and neither
report is imported into a consuming project. No dependency download, package
installation, or new application execution was performed for this check.

### Application workflows

- **[ItsDangerous](https://github.com/pallets/itsdangerous), 2026-11-30:**
  recorded pass for HTTPS and SSH Git dependencies, tag-to-commit locking, source
  installation, signing and verification, and shared-store reuse.
- **[JPG_to_PDF](https://github.com/geekyscript/JPG_to_PDF), 2026-11-27:**
  development pass for dependency discovery, synchronization from the generated
  `pyproject.toml`, and confirmed application use with Pillow.
- **[MNE-Python](https://github.com/mne-tools/mne-python), 2026-10-10:**
  recorded pass for base synchronization, editable installation, imports,
  package command execution, option discovery, and an empty option toggle.
- **[Frogmouth](https://github.com/Textualize/frogmouth), 2026-10-10:**
  recorded partial result. The unmodified project synchronizes on Python 3.15
  but its command fails in `httpcore`; a controlled Python 3.13 run passes.
- **[Flask](https://github.com/pallets/flask), 2026-10-10:** recorded pass for
  base synchronization, a Flit editable installation, imports, CLI execution,
  an in-process HTTP request, troubleshooting, and an optional dependency cycle.
- **[Black](https://github.com/psf/black), 2026-10-10:** recorded pass for
  marker-aware synchronization, dynamic Hatch metadata, formatter execution,
  troubleshooting, and a platform-marked optional dependency cycle.
- **[Pillow](https://github.com/python-pillow/Pillow), 2026-10-10:** recorded
  pass for a native editable build, PNG and JPEG encode-decode, managed
  compiler fallback, project reuse, and optional-feature discovery.
- **[ir_datasets](https://github.com/allenai/ir_datasets), 2026-10-10:**
  recorded pass for backend-supplied dynamic dependencies, native dependency
  builds, editable installation, imports, CLI execution, and option discovery.
- **[orjson](https://github.com/ijl/orjson), 2026-10-10:** recorded pass for a
  Maturin/Rust native editable build on CPython 3.15, serialization and
  deserialization, and project reuse.
- **[PCB Timelapse](https://github.com/MrJamington/pcb-timelapse),
  2026-10-26:** recorded pass for interactive initialization and for launching
  a locked external renderer from a KiCad plugin through both the PATH-selected
  and explicit NodePhell Python shim, without changing KiCad's embedded Python.
- **[ACE-Step 1.5](https://github.com/ace-step/ACE-Step-1.5), 2026-11-17–18:**
  recorded pass for the Linux ROCm 6.4 profile, a 121-package verified lock,
  dependency imports, web UI startup, and confirmed music generation on
  an AMD Radeon 880M APU, after resolving disk-space and torchao constraints.

## ItsDangerous: Git dependency installation and reuse

- **Upstream:** [pallets/itsdangerous](https://github.com/pallets/itsdangerous)
- **Requested revision:** tag `2.2.0`
- **Locked commit:** `096c8d42545d3b68ea21a4f890fb2b2d8979c0bd`
- **Test date:** 2026-11-30
- **Evidence level:** Recorded; terminal output returned for the documented
  smoke commands, with personal paths omitted here
- **NodePhell:** uncommitted Git-source implementation based on
  `39b2598e22066cd70c512e8b6529a9739bb5892a`
- **Platform and runtime:** Linux x86-64; reused managed CPython 3.12.15
- **Dependency declaration:** standard PEP 508 direct reference in a
  dependency-only `pyproject.toml`, with Python `>=3.12,<3.13`
- **Selected options:** none

Confirmed synchronization of
`itsdangerous @ git+https://github.com/pallets/itsdangerous.git@2.2.0`.
The first sync installed one release in the shared store and generated
`nodephell.lock.toml`. Its `[packages.vcs]` entry recorded the full commit above
and retained `2.2.0` as the requested revision. A subsequent run imported
ItsDangerous, signed and verified a payload, and printed version `2.2.0`.
The second installation reported **All exact releases are already available**.

The follow-up SSH test used
`itsdangerous @ git+ssh://git@github.com/pallets/itsdangerous.git@2.2.0`.
Confirmed the same locked commit, successful signing and verification, and
stored-release reuse through the existing GitHub SSH authentication.

**Outcome: passed for HTTPS and SSH tag-to-commit workflows.** This confirms
resolution, installation, application execution, and reuse of Git dependencies.
The upstream test suite was not run.

### Controlled branch and subdirectory fixture

Also confirmed the manual Git fixture passes on CPython 3.12.15:

- Moving `main` from `d7a55b762bb57b3f265ff75feab88580c33c337b` to
  `27784864cae11159d73f543d6892f5b1ca4b653e` left install and unchanged sync
  pinned to the old commit and its original behavior.
- Update followed by install selected the new behavior while retaining two
  separate stored builds with the same declared package version, `1.0`.
- A package in `packages/nested` built, imported, locked its subdirectory, and
  reused its stored build successfully.

These are controlled fixtures, not additional upstream projects. Their Git
transport uses a process-local URL rewrite to a local repository so branch
movement requires no changes to a remote repository or global Git settings.
Actual HTTPS and SSH transport are covered by the ItsDangerous runs above.

See [Git dependency validation](git-dependency-validation.md) for the exact
commands, expected results, and retained output excerpt. The 13 Git-source
unit tests in [test_vcs.py](../tests/test_vcs.py) separately cover identity
validation, conflict rejection, source isolation, and maintenance safeguards.

## JPG_to_PDF: discovery through application use

- **Upstream:** [geekyscript/JPG_to_PDF](https://github.com/geekyscript/JPG_to_PDF)
- **Local upstream revision:** `99bfd7b363fde54dd31b37a611c273e9ee94b2f4`
- **Test date:** 2026-11-27
- **Evidence level:** Development; application success was confirmed manually,
  and generated metadata and the lock were inspected locally. A full execution
  log and the exact application invocation were not retained for this entry.
- **NodePhell:** 0.3.0 release preparation, based on
  `6ba627faf68161c6687538a4e887831aba4f4e45`
- **Generated metadata:** dependency-only PEP 621 `pyproject.toml`, Python
  `>=3.12,<3.13`, and `Pillow` as the dependency for the source's `PIL` import
- **Lock result:** CPython 3.12.15 and Pillow 13.0.0, Linux x86-64

Confirmed the project works after running `nodephell discover`, then
`nodephell sync`. The generated declaration and lock show
that synchronization consumed the discovered dependency rather than requiring
a hand-written dependency file. The source imports `PIL.Image` and the
standard-library `os` module; only Pillow appears in the generated dependency
list.

**Outcome: passed for this simple project.** This is end-to-end evidence for
discovery followed by synchronization and application use. It does not establish
coverage of dynamic imports, optional features, or other projects' dependencies.
Personal checkout paths are omitted.

## Test environment for the earlier recorded runs

- **NodePhell for MNE-Python and Frogmouth:**
  `5659449462eb317fa45345687506934640a01e94`
- **NodePhell for Flask:** `8245d158ef8549b222619a2e277b57a113ce54ce`
- **NodePhell for Black:** `3d3057ec3725382562a76ba4f27e3734a80971f0`
- **NodePhell for Pillow:** `7a5e57586833ed5e0e828c2a028139edf0df472c`
- **NodePhell for ir_datasets:** `993df616abea9821dc6e5c529480b7a587596350`
- **NodePhell for orjson:** `da6ccdcac73e5c0b2ad7096611bba1a273fe36e9`
- **NodePhell for PCB Timelapse:**
  `158ad9459d98ebbf267ea10d2dc6c82be0a3db52`
- **NodePhell for ACE-Step 1.5:**
  `4ee6c598a3c3ae9a657f7d9b59219fa6ec2bb40a`
- **System:** Ubuntu 24.04, Linux x86_64
- **Management Python:** `/usr/bin/python3` 3.12.3
- **Source:** fresh clones of each GitHub default branch on 2026-10-10

## MNE-Python

- **Upstream revision:** `5ec89de232bd012240055ff2e26754c4842bf832`
- **Project version:** `1.14.0.dev85+g5ec89de23`
- **Metadata:** PEP 621, Hatch build backend, six optional features, and eight
  dependency groups
- **Python requirement:** `>=3.11`
- **Selected runtime:** CPython 3.15.0
- **Lock result:** 22 releases; editable project metadata and nine package
  commands installed

Commands and results:

```console
nodephell sync
nodephell run -c 'import mne, numpy, scipy'
mne --help
printf '1\na\n1\na\nq\n' | nodephell options
```

Synchronization, imports, and `mne --help` all returned status 0. The imports
reported MNE `1.14.0.dev85+g5ec89de23`, NumPy `2.5.3`, and SciPy `1.18.1`.
`nodephell options` listed all six extras and eight groups. The empty `data`
extra was enabled and disabled again; both changes updated only lock selection
metadata and did not resolve or install packages.

**Outcome: passed for the recorded path.** Package-heavy optional features and
the upstream test suite were not run.

## Frogmouth

- **Upstream revision:** `15c3e85a6e84b2e4a6845723acf12beb54c81eb2`
- **Project version:** `0.9.2`
- **Metadata:** Poetry runtime dependencies, one `dev` dependency group, and a
  Poetry build backend
- **Python requirement:** Poetry `^3.8`, translated to `>=3.8,<4.0`
- **Default selected runtime:** CPython 3.15.0
- **Lock result:** 16 releases; editable project metadata and five package
  commands installed

Default commands and results:

```console
nodephell sync
nodephell run -c 'import frogmouth'
frogmouth --help
printf 'q\n' | nodephell options
```

Synchronization, the top-level import, and option discovery returned status 0.
The option screen reported the Poetry `dev` group with four dependencies. The
actual `frogmouth --help` command returned status 1 while importing
`httpcore==0.17.3`: Python 3.15 rejects its attempt to assign `__module__` on a
`typing.Union` object.

For a controlled follow-up, only the local Poetry Python declaration was
changed from `^3.8` to `>=3.8,<3.14`. `nodephell sync` selected and downloaded
CPython 3.13.16, reused all 16 package releases, and prepared the editable
project again. The import and `frogmouth --help` then returned status 0. The
upstream declaration was restored afterward and the default 3.15 lock was
regenerated.

**Outcome: partial.** Poetry translation, locking, installation, editable
metadata, option discovery, and command generation work. The unmodified
project does not run on NodePhell's newest declared-compatible stable Python.
The controlled 3.13.16 result shows that bounding the interpreter restores the
application without changing its package selection.

NodePhell intentionally generates its own project lock; it does not import the
project's existing `poetry.lock`.

## Flask

- **Upstream revision:** `d086db856be187255b8ec61ef409357393020f32`
- **Project version:** `3.2.0.dev`, installed as `3.2.0.dev0`
- **Metadata:** PEP 621, Flit build backend, two optional features, seven
  dependency groups, and one project command
- **Python requirement:** `>=3.11`
- **Selected runtime:** CPython 3.15.0
- **Lock result:** six releases; four newly installed and two reused; editable
  project metadata and the `flask` command installed

Commands and results:

```console
nodephell sync
nodephell run -c \
  'import flask, blinker, click, itsdangerous, jinja2, markupsafe, werkzeug'
flask --help
nodephell run -c \
  "from flask import Flask; app=Flask(__name__); app.add_url_rule('/', 'index', lambda: {'status': 'ok'}); response=app.test_client().get('/'); assert response.status_code == 200; assert response.json == {'status': 'ok'}"
printf '\n' | nodephell troubleshoot
printf 'q\n' | nodephell options
```

Synchronization selected CPython 3.15.0 and locked Blinker 1.9.0, Click 8.5.0,
ItsDangerous 2.2.0, Jinja2 3.1.6, MarkupSafe 3.0.4, and Werkzeug 3.1.9. The
MarkupSafe release was a CPython 3.15 manylinux wheel, providing compiled-wheel
coverage. Imports, `flask --help`, and the in-process test-client request all
returned status 0; the request returned status 200 and `{"status": "ok"}`.

The interactive troubleshooter inferred `flask --help` from `[project.scripts]`
and correctly reported that no runtime fallback was needed. `nodephell options`
listed both extras and all seven groups. The `async` extra installed and exposed
`asgiref==3.12.1`; disabling it removed the selection from the lock and safely
left the now-unused shared release in the store after cleanup was declined.

**Outcome: passed for the recorded path.** The `gha-update` dependency group
contains a Python marker and was listed but not selected during this run. The
real-project option cycle exposed and prompted a correction to singular cleanup
text; the complete message now reads `1 release is no longer selected and
remains in the shared store`.

## Black

- **Upstream revision:** `c9b1148b5b8799758756cbec7c0d1ac187d37f1a`
- **Project version:** `26.10.1.dev18+gc9b1148b5`
- **Metadata:** PEP 621, Hatch with dynamic VCS versioning, four optional
  features, fourteen dependency groups, and two project commands
- **Python requirement:** `>=3.10`
- **Selected runtime:** CPython 3.15.0
- **Base lock result:** six releases; three newly installed and three reused;
  editable project metadata plus the `black` and `blackd` commands installed

Commands and results:

```console
nodephell sync
nodephell run -c \
  'import black, click, mypy_extensions, packaging, pathspec, platformdirs, pytokens'
black --version
printf 'value={"answer":42}\n' | black - --quiet
printf '1\n' | nodephell troubleshoot
printf 'q\n' | nodephell options
```

The untouched project initially exposed NodePhell's lack of standard dependency
markers through Black's Python-version-conditional `tomli` and
`typing-extensions` requirements. Commit `3d3057e` added marker preservation and
delegated evaluation to stock pip under the selected runtime. Repeating the run
at that commit produced a six-package marker-free lock: both requirements were
correctly omitted on Python 3.15. Imports and formatter commands returned status
0, and formatting stdin changed `value={"answer":42}` to
`value = {"answer": 42}`.

The interactive troubleshooter presented both project commands and successfully
ran the selected `black --help`. `nodephell options` listed all four extras and
fourteen groups. Enabling `uvloop` evaluated both platform markers: Linux
selected and imported `uvloop==0.23.0`, while Windows-only `winloop` was absent
from the lock. Disabling the extra returned to the six-package base lock and
left the safely unused shared release in the store after cleanup was declined.

**Outcome: passed for the recorded path.** Standard marker support is retained
by focused metadata and resolver tests. Black's direct-URL `diff-shades` group,
the `blackd` optional dependency path, and the upstream test suite were not run.

## Pillow

- **Upstream revision:** `d3470c327840f4c216a1610f30e7091dfd0b97c0`
- **Project version:** `13.0.0.dev0`
- **Metadata:** PEP 621 with dynamic versioning, a custom in-tree build backend,
  and six optional features
- **Python requirement:** `>=3.11`
- **Selected runtime:** CPython 3.15.0
- **Base lock result:** zero package releases; native editable project metadata
  installed

The first untouched synchronization reached Pillow's native build but failed
because the managed python-build-standalone interpreter recorded `clang` and
`llvm-ar`, neither of which existed on this host. Commit `7a5e575` made source
package and editable builds preserve explicit tool settings while replacing
unavailable recorded defaults with host `CC`, `CXX`, and `AR` tools. The next
build used `/usr/bin/cc` and `/usr/bin/ar` and proceeded to Pillow's external
JPEG development-header requirement.

Ubuntu's `libjpeg-turbo8` runtime was installed, but its development package
was not and privileged installation was unavailable. For this run,
`libjpeg-turbo8-dev` 2.1.5 was unpacked under
`~/.local/nodephell-build-deps/jpeg`; its include and library directories were
provided through `CFLAGS` and `LDFLAGS`. This was an operating-system build
prerequisite, not a NodePhell package or project modification.

Commands and results:

```console
CFLAGS="-I$HOME/.local/nodephell-build-deps/jpeg/usr/include -I$HOME/.local/nodephell-build-deps/jpeg/usr/include/x86_64-linux-gnu" \
LDFLAGS="-L$HOME/.local/nodephell-build-deps/jpeg/usr/lib/x86_64-linux-gnu" \
  nodephell sync
nodephell run -c \
  "from io import BytesIO; import PIL, PIL._imaging; from PIL import Image, features; image=Image.new('RGB',(3,2),(12,34,56)); png=BytesIO(); image.save(png,'PNG'); png.seek(0); decoded=Image.open(png); decoded.load(); assert decoded.format=='PNG' and decoded.size==(3,2) and decoded.getpixel((1,1))==(12,34,56); jpeg=BytesIO(); image.save(jpeg,'JPEG'); jpeg.seek(0); decoded_jpeg=Image.open(jpeg); decoded_jpeg.load(); assert decoded_jpeg.format=='JPEG' and decoded_jpeg.size==(3,2); assert features.check('zlib') and features.check('jpg')"
nodephell sync
printf 'q\n' | nodephell options
```

The native extension loaded from
`src/PIL/_imaging.cpython-315-x86_64-linux-gnu.so`. PNG and JPEG in-memory
round trips returned status 0. The second synchronization used no compiler or
library flags and reused the prepared editable project. Option discovery listed
all six extras: `docs`, `fpx`, `mic`, `test-arrow`, `tests`, and `xmp`.

**Outcome: passed for the recorded path.** The run proves NodePhell can prepare
and reuse a substantial native editable project when its operating-system
development prerequisites are available. Optional codecs beyond JPEG and zlib,
all optional dependency selections, and the upstream test suite were not run.

## ir_datasets

- **Upstream revision:** `76d107e3c1f9acf05875d263fcb206f94f7a356b`
- **Project version:** `0.5.11`
- **Metadata:** PEP 621 with setuptools-supplied dynamic dependencies, ten
  optional features, and one project command
- **Python requirement:** `>=3.8`
- **Selected runtime:** CPython 3.15.0
- **Lock result:** ten releases; editable project metadata and the
  `ir_datasets` command installed

The untouched project declares `dynamic = ["version", "dependencies"]` and
loads its dependencies from `requirements.txt` through setuptools. The first
synchronization showed that NodePhell had treated the dependency list as empty.
Commit `993df61` resolves the project root through its build backend and omits
the root editable from the resulting package lock. Dynamic dependency locks are
refreshed on every `sync` because a backend may obtain their metadata from
arbitrary files or code.

Resolution then reached the native `lxml` build, which reported missing libxml2
and libxslt development packages. NodePhell identified these as external system
prerequisites and gave the Debian or Ubuntu command
`sudo apt install libxml2-dev libxslt1-dev`. For this unprivileged test, those
packages and their development dependencies were unpacked under
`~/.local/nodephell-build-deps/xml` and exposed with ordinary compiler,
linker, executable, and pkg-config environment variables. They were not added
to NodePhell's store or installed by NodePhell.

Commands and results:

```console
PATH="$HOME/.local/nodephell-build-deps/xml/usr/bin:$PATH" \
CFLAGS="-I$HOME/.local/nodephell-build-deps/xml/usr/include -I$HOME/.local/nodephell-build-deps/xml/usr/include/libxml2 -I$HOME/.local/nodephell-build-deps/xml/usr/include/x86_64-linux-gnu" \
LDFLAGS="-L$HOME/.local/nodephell-build-deps/xml/usr/lib/x86_64-linux-gnu" \
PKG_CONFIG_PATH="$HOME/.local/nodephell-build-deps/xml/usr/lib/x86_64-linux-gnu/pkgconfig" \
  nodephell sync
nodephell run -c \
  "import ir_datasets, lxml, lz4, numpy, requests, tqdm, yaml; from lxml import etree; root=etree.fromstring(b'<root><item>ok</item></root>'); assert root.findtext('item')=='ok'; keys=sorted(ir_datasets.registry._registered); assert keys; dataset=ir_datasets.load(keys[0]); print(ir_datasets.__version__, len(keys), keys[0], type(dataset).__name__)"
ir_datasets --help
nodephell options
```

The lock contains Certifi 2026.7.22, Charset-Normalizer 3.5.2, IDNA 3.20,
lxml 5.4.0, lz4 4.4.5, NumPy 2.5.3, PyYAML 6.0.3, Requests 2.34.2, tqdm
4.70.1, and urllib3 2.8.0. The smoke test imported every direct dependency,
parsed XML through the native lxml extension, found 769 registered datasets,
and loaded the first registry entry without downloading dataset content. The
project command returned its help successfully. Option discovery listed all
ten extras. A second synchronization refreshed backend metadata and reused all
exact package releases and the prepared editable project.

**Outcome: passed for the recorded path.** The run validates dynamic dependency
resolution and native package building when external headers are available.
No optional feature was selected, no dataset content was downloaded, and the
upstream test suite was not run.

## orjson

- **Upstream revision:** `bd00937c5c46ab20eb5d7fe1cfc034b906c4578f`
- **Project version:** `3.13.0`
- **Metadata:** PEP 621, Maturin build backend, and no package dependencies
- **Python requirement:** `>=3.10`
- **Selected runtime:** CPython 3.15.0
- **Lock result:** zero package releases; native editable project metadata
  installed

The host initially had no `rustc` or `cargo` on `PATH`. During the untouched
editable build, Maturin's build environment bootstrapped Rust 1.99.0 through
its `puccinialin` cache under `~/.cache`. That 647 MB toolchain is owned by the
external build backend, not NodePhell's runtime or package store. The resulting
extension was built at
`pysrc/orjson/orjson.cpython-315-x86_64-linux-gnu.so`.

Commands and results:

```console
nodephell sync
nodephell run -c \
  "import dataclasses, datetime, orjson; Record=dataclasses.make_dataclass('Record',[('value',int),('when',datetime.datetime)]); record=Record(42,datetime.datetime(2026,10,10,tzinfo=datetime.timezone.utc)); encoded=orjson.dumps(record); decoded=orjson.loads(encoded); assert decoded=={'value':42,'when':'2026-10-10T00:00:00+00:00'}; print(orjson.__version__, encoded.decode())"
nodephell sync
```

The first synchronization built and prepared `orjson==3.13.0`. The smoke test
returned status 0, reported version 3.13.0, and round-tripped the dataclass to
`{"value":42,"when":"2026-10-10T00:00:00+00:00"}`. The second synchronization
reported that the lock already matched, reused the empty package composition,
and reused the prepared editable project without rebuilding it.

**Outcome: passed for the recorded path.** No NodePhell change was required.
The upstream test suite, performance benchmarks, packaging commands, and
non-Linux targets were not run.

## PCB Timelapse

- **Upstream revision:** `d391d069cb098c235c7d7b1a93e2e92b29af38c6`
- **Project version:** `1.0.0`
- **Test date:** 2026-10-26
- **System:** Linux Mint 22.3, Linux x86_64
- **Application:** KiCad 10.0.7 (`10.0.7~ubuntu24.04.1`)
- **Metadata:** no upstream Python project metadata; `nodephell init` created a
  local dependency-only PEP 621 project inside the plugin directory
- **Python requirement:** `>=3.12,<3.13`
- **Selected runtime:** CPython 3.12.15
- **Direct dependencies:** PyMuPDF and Pillow
- **Selected options:** none
- **Lock result:** 13 releases, including PyMuPDF 2.0 and Pillow 13.0.0

The plugin has two intentionally separate Python contexts. KiCad's embedded
Python runs the action plugin, recording code, and render dialog. The dialog
then launches `render.py` as an external subprocess because rendering requires
PyMuPDF and Pillow. Initializing the plugin directory was interactive: the
project name, version, Python 3.12 line, and two direct dependencies were
entered through `nodephell init`; the command then created the project metadata,
resolved and wrote `nodephell.lock.toml`, installed the selected runtime and
packages, and prepared the project without a virtual environment.

The KiCad render dialog successfully launched the external renderer with each
of these values in its Python field:

```text
python
<user-home>/.local/bin/python
```

The first form selected the NodePhell shim through the application's inherited
`PATH`; the second addressed the same shim explicitly. In both cases the shim
received the absolute path to `render.py`, discovered the adjacent project and
lock from that script path, and selected CPython 3.12.15 with the locked package
composition. KiCad's embedded interpreter and package paths were not replaced.

Script-path discovery was independently repeated from outside the project:

```console
cd /tmp
python "$HOME/pcb-timelapse/pcb_timelapse/render.py" --help
"$HOME/.local/bin/python" \
  "$HOME/pcb-timelapse/pcb_timelapse/render.py" --help
```

Both commands returned status 0 and printed the renderer's argument help. The
interactive KiCad rendering workflow also ran with both launcher forms. Display
issues observed in the plugin's render screen were reported as upstream UI
issues; dependency selection and renderer startup succeeded.

On 2026-11-17, the checkout was updated to PCB Timelapse 1.3.0, commit
`ea33c06fbe86d4d3dd1ff780fd65ab6990f54e5d`. All six plugin Python files passed
syntax checks, and the renderer's direct dependencies remained PyMuPDF and
Pillow. The existing lock retained all 13 package pins, artifact hashes, and
CPython 3.12.15; only its source fingerprint was refreshed to match the current
NodePhell fingerprint format. Confirmed that the explicit-shim help
command above exited successfully and that rendering through the previously
described KiCad workflow completed with no issues. This follow-up validates
the same dependency configuration for the recorded 1.0.0 and 1.3.0 revisions;
it does not establish coverage for intervening releases.

**Outcome: passed for the recorded path.** This demonstrates a GUI application
whose embedded Python remains application-owned while a dependency-bearing
child script uses a NodePhell-locked historical runtime. No KiCad host adapter
and no NodePhell change were required. It does not test injecting packages into
KiCad's embedded interpreter, other KiCad versions, or non-Linux platforms.

### Catalogue import and renderer startup — 2026-12-02

Confirmed a fresh path through the published shared configuration rather than
recreating dependency metadata with `init`. The catalogue's PCB Timelapse
configuration was retrieved and imported into a disposable dependency directory.
Only `render.py` was copied from the unchanged 1.3.0 source file at
`ea33c06fbe86d4d3dd1ff780fd65ab6990f54e5d`; the imported declaration and lock
were preserved.

`nodephell install` reported all exact releases already available, reusing
all 13 locked releases and managed CPython 3.12.15. Then
`nodephell run render.py --help` printed renderer usage without import errors.
One pre-existing package command was retained with a warning; it did not
prevent this project invocation.

**Outcome: passed for catalogue import, release reuse, and renderer startup.**
The transfer runner and separate browser checks also passed retrieval, caching,
offline operation, cancellation, and optional original backups. No full video
render was repeated during this follow-up. See
[published catalogue validation](catalogue-validation.md) for its scope and
sanitized evidence. This does not expand the earlier platform or revision claims.

## ACE-Step 1.5, Linux ROCm 6.4

- **Upstream revision:** `ca1e85fe9430179831e6bc6be790c332190a3866`
- **Project version:** 1.5.0 (`v0.1.8-21-gca1e85f` checkout)
- **Test dates:** 2026-11-17–18
- **System:** Linux Mint 22.3, Linux x86_64
- **Metadata:** PEP 621 plus separate platform requirements files and manual
  accelerator installation instructions
- **Python requirement:** `>=3.11,<3.13`
- **Selected runtime:** managed CPython 3.12.15
- **Selected profile:** Linux ROCm 6.4, with no optional dependency groups
- **Lock result:** 121 releases with an exact HTTPS artifact and SHA-256 for
  each package

The upstream Linux ROCm guide expresses one environment as two pip commands:
first install torch, torchvision, torchaudio, and xformers from the ROCm 6.4
index, then install `requirements-rocm-linux.txt`. Comments in the latter also
describe a separate local nano-vllm installation. Those instructions are not
one complete machine-readable dependency input, and NodePhell deliberately did
not add project-specific parsing for them.

For this run, `requirements-rocm64-linux-complete.txt` converted the documented
sequence into ordinary pip requirements syntax. It added the ROCm 6.4 index,
pinned torch 2.9.1+rocm6.4, torchvision 0.24.1+rocm6.4, and torchaudio
2.9.1+rocm6.4, selected xformers 0.0.33.post2 by exact wheel URL, and included
the upstream Linux requirements with `-r`. nano-vllm was intentionally omitted:
the upstream ROCm instructions select ACE-Step's `pt` backend, while the local
nano-vllm metadata currently selects a CUDA FlashAttention artifact on Linux.

Command exercised:

```console
nodephell sync -r requirements-rocm64-linux-complete.txt
```

Stock pip resolved the complete closure under CPython 3.12.15. The resulting
lock selected the intended ROCm builds and did not select the project's normal
Linux CUDA torch stack. The PyTorch index omitted SHA-256 for
`pytorch-triton-rocm==3.5.1`, and the report also lacked SHA-256 for the selected
Jinja2 wheel. Commit `4ee6c59` added a generic recovery path which downloaded
each exact resolved HTTPS artifact through stock pip and computed the missing
digest locally. Focused regression coverage and the complete 203-test suite
passed. The final lock contains hashes for both recovered artifacts as well as
torch, torchvision, torchaudio, and xformers.

The shared store already contained 24 of the 121 selected releases, so
NodePhell scheduled 97 installations. Seventy-seven completed before the
4.473 GB `torch==2.9.1+rocm6.4` wheel exhausted the system disk during
extraction. Stock pip returned `OSError: [Errno 28] No space left on device`.
NodePhell did not commit a partial torch release; its atomic staging directory
was cleaned, while the complete generated lock remained available.

On 2026-11-18, synchronization completed after freeing disk space.
The initially unpinned torchao selected an incompatible 0.18.0 build, causing
PEFT imports to fail through Transformers. Adding `torchao==0.15.0` to the
complete profile selected `0.15.0+rocm6.4`; synchronization installed one
release and reused the existing torch installation. Verified joint
imports of torch 2.9.1+rocm6.4, torchao 0.15.0+rocm6.4, and PEFT 0.21.3.

The application workflow used:

```console
nodephell sync --requirements requirements-rocm64-linux-complete.txt
./start_gradio_ui_rocm.sh
```

With no venv activated, the ROCm launcher invoked `python3` through NodePhell's
PATH shim despite printing its generic "Using system Python" message. The
interpreter path identified managed CPython 3.12.15, torch loaded from the
selected NodePhell composition, and HIP reported `6.4.43484-123eb5128`.
The application detected an AMD Radeon 880M and downloaded its models.
Subsequently confirmed that the web interface opened and generated
music successfully without uv or a virtual environment.

**Outcome: passed for the recorded path.** The run covers generic profile
resolution, hash recovery, historical-store reuse, GPU detection, web UI
startup, and successful music generation. The shared profile and updated lock
are available in the
[ACE-Step configuration](https://github.com/JustTryingToGetSomeWorkDone/NodePhell-Lockfiles/tree/main/projects/ace-step/1.5.0/linux-x86_64-rocm64).
The original storage failure and torchao correction are retained above as
reproduction requirements. Optional training, other backends or GPUs, and the
upstream test suite were not exercised.

### RX 9070 XT with ROCm 7.2

An additional configuration was tested successfully on an AMD Radeon RX 9070 XT
at home. Its README records a 2026-11-18 test against the same ACE-Step revision.
Confirmed working music generation.

This configuration locks 122 package releases and CPython 3.12.16, including
torch 2.11.0+rocm7.2, torchvision 0.26.0+rocm7.2, torchaudio 2.11.0+rocm7.2,
torchao 0.17.0+rocm7.2, xformers 0.0.36, and mslk 1.1.0+rocm7.2.26015.
The supplied launcher removes the default RDNA3 architecture override and
handles an unset `LANGUAGE` under `set -u`. It uses the `pt` backend.

Preparation and launch use:

```console
nodephell sync --requirements requirements-rocm72-linux-complete.txt
./start_gradio_ui_rocm.sh
```

On 2026-11-19, local checks verified that the supplied lock fingerprints match
the profile and upstream metadata, all 122 artifact records load successfully,
and the launcher passes Bash syntax checking. The GPU workflow was tested
manually; it was not rerun during these documentation checks. The configuration
and launcher are available in the
[RX 9070 XT profile](https://github.com/JustTryingToGetSomeWorkDone/NodePhell-Lockfiles/tree/main/projects/ace-step/1.5.0/linux-x86_64-rocm72).

## Add a project

Copy this record for each compatibility run:

```markdown
## Project name

- **Upstream repository and revision:** URL and commit or release
- **Test date:** YYYY-MM-DD
- **NodePhell revision:** commit
- **System:** operating system and architecture
- **Python requirement and selected runtime:** requirement and exact version
- **Metadata style:** PEP 621, Poetry, or another supported form
- **Selected options:** extras or dependency groups, or none
- **Commands:** exact preparation and smoke commands
- **Outcome:** passed, partial, or blocked, with the observed behavior
- **Changes prompted:** NodePhell commits, issues, or none
- **Known limits:** untested or unsupported paths
- **Evidence:** logs, tests, or fixtures retained in the repository
```

Prefer a small representative smoke test over a vague claim that the whole
project works. Preserve failures too: a blocked project is useful evidence when
the unsupported declaration or runtime behavior is named precisely.
