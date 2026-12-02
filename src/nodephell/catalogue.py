# SPDX-License-Identifier: GPL-3.0-only

"""Static shared configuration catalogues, verified retrieval, and file transfer."""

from __future__ import annotations

from dataclasses import dataclass
import hashlib
import json
import os
from pathlib import Path, PurePosixPath
import platform
import re
import shlex
import shutil
import subprocess
import tempfile
import time
import tomllib
from urllib.error import HTTPError, URLError
from urllib.parse import quote, urlsplit
from urllib.request import HTTPRedirectHandler, Request, build_opener
import uuid

from .errors import NodePhellError
from .locking import exclusive_store_lock
from .metadata import (
    LOCK_FILENAMES, NODEPHELL_LOCK_FILENAME, _locked_packages,
    _nodephell_table, _requirement_file_fingerprints, _requirements_include,
    _locked_runtime, discover_project, load_project, normalize_name, project_lock_path,
)
from .runtime import data_root


DEFAULT_REPOSITORY = (
    "https://raw.githubusercontent.com/JustTryingToGetSomeWorkDone/"
    "NodePhell-Lockfiles/main"
)
DESCRIPTOR = "configuration.toml"
CATALOGUE = "catalogue.json"
CONTRIBUTION_REPORTS = ("contribution-review.json", "contribution-review.md")
_LIMIT = 16 * 1024 * 1024
_TTL = 24 * 60 * 60
_DESCRIPTOR_FIELDS = {
    "schema-version", "upstream", "summary", "notes", "target-directory",
    "tested-versions", "tested-commits", "platforms", "files",
    "source-commit", "working-tree-changes", "collection",
}


def _descriptor(path: Path) -> dict:
    try:
        data = tomllib.loads(_read(path).decode("utf-8"))
    except (ValueError, UnicodeError) as error:
        raise NodePhellError(f"invalid {path}: {error}") from error
    if set(data) - _DESCRIPTOR_FIELDS or type(data.get("schema-version", 1)) is not int or data.get("schema-version", 1) != 1:
        raise NodePhellError(f"unsupported configuration descriptor: {path}")
    for key in ("upstream", "summary", "notes", "target-directory", "source-commit"):
        if key in data and not isinstance(data[key], str):
            raise NodePhellError(f"{key} must be text in {path}")
    for key in ("tested-versions", "tested-commits", "platforms", "working-tree-changes"):
        if key in data and (not isinstance(data[key], list) or not all(isinstance(value, str) and value for value in data[key])):
            raise NodePhellError(f"{key} must be a list of nonempty strings in {path}")
    recipe = data.get("collection", {})
    if not isinstance(recipe, dict) or set(recipe) - {"project-name", "version", "configuration"}:
        raise NodePhellError(f"invalid [collection] export hints in {path}")
    for value in recipe.values():
        if "/" in relative_path(value):
            raise NodePhellError(f"collection identity hints must be single path segments in {path}")
    data.pop("schema-version", None)
    return data


def detected_platform(artifact: str | None = None) -> str:
    if artifact is not None:
        architecture = next((name for name in ("x86_64", "aarch64") if name in artifact), None)
        if architecture and "linux" in artifact:
            return f"linux-{architecture}"
        raise NodePhellError("cannot derive the target platform from the locked runtime; provide platforms in --metadata")
    machine = platform.machine().lower()
    machine = {"amd64": "x86_64", "arm64": "aarch64"}.get(machine, machine)
    return f"{platform.system().lower()}-{machine}"


def relative_path(value: object) -> str:
    if (
        not isinstance(value, str) or not value or "\\" in value or ":" in value
        or any(ord(c) < 32 or ord(c) == 127 for c in value)
        or any(part in {"", ".", ".."} or part.startswith(".") for part in value.split("/"))
        or PurePosixPath(value).is_absolute()
    ):
        raise NodePhellError("configuration paths must be relative and contain no hidden or parent segments")
    return value


def _inside(root: Path, relative: str) -> Path:
    relative_path(relative)
    path = root
    for part in PurePosixPath(relative).parts:
        path = path / part
        if path.is_symlink():
            raise NodePhellError(f"refusing configuration path through a symlink: {path}")
    return path


def _read(path: Path) -> bytes:
    try:
        if not path.is_file() or path.stat().st_size > _LIMIT:
            raise NodePhellError(f"configuration file is missing or exceeds 16 MiB: {path}")
        return path.read_bytes()
    except OSError as error:
        raise NodePhellError(f"cannot read {path}: {error}") from error


def _digest(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _atomic(path: Path, data: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = None
    try:
        with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as output:
            temporary = Path(output.name)
            output.write(data)
        temporary.replace(path)
    finally:
        if temporary is not None:
            temporary.unlink(missing_ok=True)


def _json(data: object) -> bytes:
    return (json.dumps(data, indent=2, ensure_ascii=True) + "\n").encode()


def validate_catalogue(data: object) -> dict:
    if not isinstance(data, dict) or type(data.get("schema-version")) is not int or data["schema-version"] != 1 or not isinstance(data.get("entries"), list):
        raise NodePhellError("unsupported or invalid configuration catalogue")
    seen = set()
    for entry in data["entries"]:
        if not isinstance(entry, dict):
            raise NodePhellError("invalid configuration catalogue entry")
        identifier = relative_path(entry.get("id"))
        if len(identifier.split("/")) != 3 or identifier in seen:
            raise NodePhellError("configuration IDs must be unique project/version/configuration paths")
        seen.add(identifier)
        if entry.get("directory") != "projects/" + identifier:
            raise NodePhellError("configuration directory does not match its ID")
        relative_path(entry["directory"])
        for key in ("summary", "upstream", "notes", "source-commit"):
            if not isinstance(entry.get(key, ""), str):
                raise NodePhellError(f"invalid configuration {key}")
            if any((ord(c) < 32 and c not in "\n\t") or ord(c) == 127 for c in entry.get(key, "")):
                raise NodePhellError("configuration text contains terminal control characters")
        target = entry.get("target-directory", "")
        if not isinstance(target, str):
            raise NodePhellError("invalid configuration target directory")
        if target:
            relative_path(target)
        for key in ("tested-versions", "tested-commits", "platforms", "working-tree-changes"):
            values = entry.get(key, [])
            if not isinstance(values, list) or not all(isinstance(v, str) and v for v in values):
                raise NodePhellError(f"invalid configuration {key}")
        files = entry.get("files")
        if not isinstance(files, list) or not files:
            raise NodePhellError("configuration must list its files")
        paths, targets = set(), set()
        for file in files:
            if not isinstance(file, dict):
                raise NodePhellError("invalid configuration file record")
            path = relative_path(file.get("path"))
            destination = file.get("destination")
            if destination is not None:
                relative_path(destination)
            if path in paths or (destination is not None and destination in targets):
                raise NodePhellError("duplicate configuration file path or destination")
            paths.add(path)
            if destination is not None:
                relative_path(destination)
                targets.add(destination)
            if (
                not isinstance(file.get("sha256"), str)
                or re.fullmatch(r"[0-9a-f]{64}", file["sha256"]) is None
                or type(file.get("size")) is not int or not 0 <= file["size"] <= _LIMIT
                or not isinstance(file.get("executable", False), bool)
            ):
                raise NodePhellError("invalid configuration file identity")
        if sum(name in targets for name in LOCK_FILENAMES) > 1:
            raise NodePhellError("configuration contains conflicting lock filenames")
        if any(other.startswith(name + "/") for name in targets for other in targets):
            raise NodePhellError("configuration destinations overlap as files and directories")
    return data


def build_catalogue(root: Path, *, write: bool = True, strict: bool = False) -> dict:
    root = root.expanduser().resolve()
    entries = []
    projects = _inside(root, "projects")
    if not projects.is_dir():
        raise NodePhellError(f"collection has no projects directory: {root}")
    for directory in sorted(projects.glob("*/*/*")):
        if directory.is_symlink():
            raise NodePhellError(f"collection contains a symlink: {directory}")
        if not directory.is_dir():
            continue
        identifier = directory.relative_to(projects).as_posix()
        _inside(projects, identifier)
        descriptor = _inside(directory, DESCRIPTOR)
        if strict and not descriptor.is_file():
            raise NodePhellError(f"missing {descriptor}; generate contribution metadata with 'nodephell catalogue export'")
        metadata = _descriptor(descriptor) if descriptor.exists() else {}
        hints = metadata.pop("collection", {})
        if strict:
            for key, actual in zip(("project-name", "version", "configuration"), identifier.split("/")):
                if key in hints and hints[key] != actual:
                    raise NodePhellError(f"collection identity hint does not match directory: {descriptor}")
        if strict:
            _check_publication_metadata(metadata, descriptor)
        declared = metadata.pop("files", None)
        if declared is None:
            declared = {
                path.name: path.name for path in sorted(directory.iterdir())
                if path.name in {"pyproject.toml", *LOCK_FILENAMES}
                or (path.suffix == ".txt" and path.name.startswith(("requirements", "constraints")))
            }
        if not isinstance(declared, dict) or not all(isinstance(v, str) for v in declared.values()):
            raise NodePhellError(f"invalid [files] table in {descriptor}")
        files = []
        for name, destination in sorted(declared.items()):
            path = _inside(directory, name)
            contents = _read(path)
            if strict:
                _check_published_input(destination, contents, metadata, descriptor)
            files.append({
                "path": name, "destination": relative_path(destination),
                "sha256": _digest(contents), "size": len(contents),
                "executable": bool(path.stat().st_mode & 0o111),
            })
        if (directory / "README.md").exists() and "README.md" not in declared:
            contents = _read(_inside(directory, "README.md"))
            files.append({"path": "README.md", "destination": None,
                          "sha256": _digest(contents), "size": len(contents), "executable": False})
        entries.append({
            "id": identifier, "directory": "projects/" + identifier,
            "summary": "", "upstream": "", "notes": "",
            "tested-versions": [], "tested-commits": [], "platforms": [],
            "target-directory": "", **metadata, "files": files,
        })
    data = validate_catalogue({"schema-version": 1, "entries": entries})
    if write:
        _atomic(root / CATALOGUE, _json(data))
    return data


def _check_published_input(name: str, contents: bytes, metadata: dict, descriptor: Path) -> None:
    if not name.endswith(".toml"):
        return
    try:
        data = tomllib.loads(contents.decode("utf-8"))
    except (ValueError, UnicodeError) as error:
        raise NodePhellError(f"invalid TOML input {name} listed in {descriptor}") from error
    if Path(name).name not in LOCK_FILENAMES:
        return
    if data.get("lock-version") != "1.0":
        raise NodePhellError(f"unsupported lock version in {name}")
    _locked_packages(data, Path(name))
    runtime = _locked_runtime(data, Path(name))
    if runtime and metadata["platforms"] != [detected_platform(runtime.platform)]:
        raise NodePhellError(f"platform metadata conflicts with the locked runtime in {descriptor}")


def _check_publication_metadata(metadata: dict, path: Path) -> None:
    required = ("upstream", "summary", "platforms", "files")
    if any(key not in metadata for key in required) or not metadata.get("upstream") or not metadata.get("summary") or not metadata.get("platforms") or not metadata.get("files"):
        raise NodePhellError(f"incomplete contribution metadata in {path}; regenerate it with catalogue export or supply a complete --metadata file")
    source = metadata["upstream"]
    if not isinstance(source, str) or not source.startswith("https://"):
        raise NodePhellError(f"upstream must be a public HTTPS project URL in {path}")
    _location(source)
    commits = metadata.get("tested-commits", [])
    if not isinstance(commits, list) or any(not isinstance(value, str) or re.fullmatch(r"(?:[0-9a-f]{40}|[0-9a-f]{64})", value) is None for value in commits):
        raise NodePhellError(f"tested commits must be full Git commit IDs in {path}")
    base = metadata.get("source-commit", "")
    if base and (not isinstance(base, str) or re.fullmatch(r"(?:[0-9a-f]{40}|[0-9a-f]{64})", base) is None):
        raise NodePhellError(f"source-commit must be a full Git commit ID in {path}")
    if not commits and not metadata.get("tested-versions") and not base:
        raise NodePhellError(f"no project revision is recorded in {path}; provide a tested version or commit")


def check_catalogue(root: Path) -> dict:
    """Read-only publication check suitable for any CI provider."""
    data = build_catalogue(root, write=False, strict=True)
    path = root.expanduser().resolve() / CATALOGUE
    if not path.is_file():
        raise NodePhellError("catalogue.json is missing; run 'nodephell catalogue build REPOSITORY'")
    try:
        committed = validate_catalogue(json.loads(_read(path)))
    except (ValueError, UnicodeError) as error:
        raise NodePhellError("catalogue.json is invalid; regenerate it") from error
    if committed != data:
        raise NodePhellError("catalogue.json is stale; run 'nodephell catalogue build REPOSITORY' and include the regenerated file")
    return data


def repository_setting(location: str | None = None, user_home: Path | None = None) -> str:
    path = data_root(user_home) / "catalogue" / "source.json"
    if location is not None:
        normalized = _location(location)
        _atomic(path, _json({"repository": normalized}))
        return normalized
    if path.exists():
        try:
            return _location(json.loads(_read(path))["repository"])
        except (ValueError, KeyError, TypeError) as error:
            raise NodePhellError(f"invalid catalogue source setting: {path}") from error
    return DEFAULT_REPOSITORY


def _location(location: str) -> str:
    if not isinstance(location, str) or not location.strip():
        raise NodePhellError("repository location must be a directory or HTTPS base URL")
    if location.startswith("https://"):
        try:
            parsed = urlsplit(location)
            parsed.port
        except ValueError as error:
            raise NodePhellError("invalid HTTPS repository location") from error
        if not parsed.netloc or parsed.username is not None or parsed.password is not None or parsed.query or parsed.fragment:
            raise NodePhellError("catalogue repositories require credential-free HTTPS base URLs")
        location = location.rstrip("/")
        return location[:-len("/" + CATALOGUE)] if location.endswith("/" + CATALOGUE) else location
    if "://" in location:
        raise NodePhellError("use a local collection directory or an HTTPS base URL")
    return str(Path(location).expanduser().resolve())


class _HTTPSRedirects(HTTPRedirectHandler):
    def redirect_request(self, request, fp, code, msg, headers, newurl):
        _location(newurl)
        if not newurl.startswith("https://"):
            raise NodePhellError("refusing a catalogue redirect outside HTTPS")
        return super().redirect_request(request, fp, code, msg, headers, newurl)


class Collection:
    def __init__(self, location: str | None = None, user_home: Path | None = None):
        self.location = _location(location) if location is not None else repository_setting(user_home=user_home)
        self.remote = self.location.startswith("https://")
        self.cache = data_root(user_home) / "catalogue" / "cache" / _digest(self.location.encode())
        self.objects = data_root(user_home) / "catalogue" / "objects"
        self.status = "local collection"

    def _fetch(self, path: str, headers: dict | None = None) -> tuple[bytes, dict]:
        url = self.location + "/" + quote(relative_path(path), safe="/")
        request = Request(url, headers={"User-Agent": "NodePhell-catalogue", **(headers or {})})
        with build_opener(_HTTPSRedirects()).open(request, timeout=20) as response:
            data = response.read(_LIMIT + 1)
            if len(data) > _LIMIT:
                raise NodePhellError("remote configuration file exceeds 16 MiB")
            return data, {key.lower(): value for key, value in response.headers.items()}

    def catalogue(self, *, refresh: bool = False, offline: bool = False) -> dict:
        if not self.remote:
            return build_catalogue(Path(self.location), write=False)
        cached = self.cache / CATALOGUE
        state = self.cache / "http.json"
        metadata = {}
        if state.exists():
            try:
                metadata = json.loads(_read(state))
                if not isinstance(metadata, dict):
                    metadata = {}
            except ValueError:
                metadata = {}
        cache_valid = False
        if cached.exists():
            try:
                validate_catalogue(json.loads(_read(cached)))
                cache_valid = True
            except (NodePhellError, ValueError, UnicodeError):
                if offline:
                    raise NodePhellError("cached catalogue is invalid; connect to refresh it")
        recent = cache_valid and time.time() - cached.stat().st_mtime < _TTL
        if offline or (recent and not refresh):
            if not cached.exists():
                raise NodePhellError("no cached catalogue is available; connect once or use a local collection")
            self.status = "cached catalogue (offline)" if offline else "cached catalogue"
            contents = _read(cached)
        else:
            headers = {}
            if cache_valid and isinstance(metadata.get("etag"), str):
                headers["If-None-Match"] = metadata["etag"]
            if cache_valid and isinstance(metadata.get("modified"), str):
                headers["If-Modified-Since"] = metadata["modified"]
            try:
                contents, response = self._fetch(CATALOGUE, headers)
                parsed = validate_catalogue(json.loads(contents))
                _atomic(cached, contents)
                _atomic(state, _json({"etag": response.get("etag"), "modified": response.get("last-modified")}))
                self.status = "downloaded catalogue"
                return parsed
            except HTTPError as error:
                if error.code == 304 and cached.exists():
                    os.utime(cached, None)
                    self.status = "cached catalogue (server confirmed unchanged)"
                    contents = _read(cached)
                else:
                    return self._fallback(cached, error)
            except (URLError, OSError) as error:
                return self._fallback(cached, error)
            except (ValueError, UnicodeError) as error:
                raise NodePhellError("remote catalogue is not valid JSON") from error
        try:
            return validate_catalogue(json.loads(contents))
        except (ValueError, UnicodeError) as error:
            raise NodePhellError("cached catalogue is invalid; refresh it") from error

    def _fallback(self, cached: Path, error: Exception) -> dict:
        if cached.exists():
            self.status = "using stale cached catalogue; refresh failed"
            try:
                return validate_catalogue(json.loads(_read(cached)))
            except (ValueError, UnicodeError) as invalid:
                raise NodePhellError("cached catalogue is invalid; refresh it") from invalid
        raise NodePhellError(
            f"cannot retrieve catalogue from {self.location}: {error}",
            guidance="Use a local collection with --repository PATH, or publish catalogue.json at that HTTPS location.",
        ) from error

    def file(self, entry: dict, file: dict, *, offline: bool = False) -> bytes:
        validate_catalogue({"schema-version": 1, "entries": [entry]})
        path = entry["directory"] + "/" + file["path"]
        cached = self.objects / file["sha256"]
        downloaded = False
        if not self.remote:
            contents = _read(_inside(Path(self.location), path))
        else:
            contents = None
            if cached.exists():
                try:
                    contents = _read(cached)
                except NodePhellError:
                    pass
                if contents is not None and (len(contents) != file["size"] or _digest(contents) != file["sha256"]):
                    contents = None
            if contents is None:
                if offline:
                    raise NodePhellError(f"configuration file is not cached or its cached copy is damaged: {path}")
                try:
                    contents, _ = self._fetch(path)
                    downloaded = True
                except (URLError, OSError) as error:
                    raise NodePhellError(f"cannot retrieve configuration file {path}: {error}") from error
        if len(contents) != file["size"] or _digest(contents) != file["sha256"]:
            raise NodePhellError(f"configuration checksum mismatch: {path}; refresh the catalogue")
        if downloaded:
            _atomic(cached, contents)
        return contents


@dataclass(frozen=True)
class ProjectIdentity:
    root: Path
    upstream: str = ""
    name: str = ""
    version: str = ""
    commit: str = ""


def _git(root: Path, *arguments: str) -> str:
    try:
        result = subprocess.run(
            ["git", "-C", str(root), *arguments], capture_output=True, text=True,
            timeout=5, check=False,
        )
        return result.stdout.strip() if result.returncode == 0 else ""
    except (OSError, subprocess.TimeoutExpired):
        return ""


def identify_project(start: Path) -> ProjectIdentity:
    root = start.expanduser().resolve()
    if not root.is_dir():
        raise NodePhellError(f"project directory does not exist: {root}")
    git_root = _git(root, "rev-parse", "--show-toplevel")
    if git_root:
        root = Path(git_root).resolve()
    else:
        root = discover_project(root) or root
    name, version, table = root.name, "", {}
    if (root / "pyproject.toml").is_file():
        try:
            table = tomllib.loads(_read(root / "pyproject.toml").decode()).get("project", {})
            if not isinstance(table, dict):
                table = {}
            name, version = table.get("name", name), table.get("version", "")
            if not isinstance(name, str) or not isinstance(version, str):
                name, version = root.name, ""
        except (ValueError, UnicodeError):
            pass
    source = _git(root, "remote", "get-url", "origin")
    if not source and (root / "pyproject.toml").is_file():
        urls = table.get("urls", {}) if isinstance(table, dict) else {}
        if isinstance(urls, dict):
            normalized_urls = {key.lower(): value for key, value in urls.items()}
            source = next((normalized_urls[key] for key in ("repository", "source", "homepage") if isinstance(normalized_urls.get(key), str)), "")
    tag = _git(root, "describe", "--tags", "--exact-match")
    if re.fullmatch(r"v?[0-9][A-Za-z0-9._+-]*", tag):
        version = tag.removeprefix("v")
    elif git_root and not _git(root, "ls-files", "--error-unmatch", "pyproject.toml"):
        # A locally generated dependency declaration can contain a placeholder
        # version. It is not evidence of an upstream release.
        version = ""
    return ProjectIdentity(root, source, name, version, _git(root, "rev-parse", "HEAD"))


def upstream_identity(value: str) -> str:
    if value.startswith("git+"):
        value = value[4:]
    if value.startswith("git@") and ":" in value and "://" not in value:
        value = "ssh://" + value.replace(":", "/", 1)
    try:
        parsed = urlsplit(value)
        if parsed.scheme not in {"https", "http", "ssh", "git"} or not parsed.hostname:
            return ""
        host = parsed.hostname.casefold() + (f":{parsed.port}" if parsed.port else "")
        return (host + parsed.path.rstrip("/").removesuffix(".git"))
    except ValueError:
        return ""


def matching_entries(entries: list[dict], identity: ProjectIdentity, query: str = "") -> list[tuple[dict, tuple[str, ...]]]:
    result = []
    for entry in entries:
        text = " ".join([
            entry["id"], entry.get("summary", ""), entry.get("upstream", ""),
            *entry.get("tested-versions", []), *entry.get("tested-commits", []),
        ]).casefold()
        if query and not all(word in text for word in query.casefold().split()):
            continue
        reasons = []
        if identity.upstream and upstream_identity(identity.upstream) == upstream_identity(entry.get("upstream", "")):
            reasons.append("same upstream")
        elif normalize_name(identity.name) == normalize_name(entry["id"].split("/")[0]):
            reasons.append("matching project name")
        if identity.commit and identity.commit in entry.get("tested-commits", []):
            reasons.append("tested commit")
        if reasons and identity.version and identity.version in entry.get("tested-versions", []):
            reasons.append("tested version")
        result.append((entry, tuple(reasons)))
    weights = {"same upstream": 100, "matching project name": 40, "tested commit": 200, "tested version": 10}
    return sorted(result, key=lambda item: (-sum(weights[reason] for reason in item[1]), item[0]["id"]))


def import_configuration(
    collection: Collection, entry: dict, start: Path, *, replace: bool = False,
    offline: bool = False, confirm=None, announce=print, user_home: Path | None = None,
    in_place: bool = False, backup: bool = True, confirm_backup=None,
) -> Path | None:
    identity = identify_project(start)
    root = start.expanduser().resolve() if in_place else identity.root
    if entry.get("target-directory") and not in_place:
        root = _inside(root, entry["target-directory"])
    if not root.is_dir():
        raise NodePhellError(
            f"expected configuration destination does not exist: {root}",
            guidance=(
                "Run 'nodephell catalogue' from the directory of the project "
                "you want to import files into, or pass "
                "'--project /path/to/project' to catalogue browse or import.\n"
                f"Detected project root: {identity.root}\n"
                f"This configuration expects its files in: {root}\n"
                "For an installed plugin or application whose dependency files "
                "belong directly in a different directory, use "
                "'catalogue import --project /path/to/dependency-directory "
                "--in-place'."
            ),
        )
    validate_catalogue({"schema-version": 1, "entries": [entry]})
    files = {file["destination"]: file for file in entry["files"] if file.get("destination") is not None}
    if not files:
        raise NodePhellError("configuration has no installable files")
    backup_directory = None
    with exclusive_store_lock(root / NODEPHELL_LOCK_FILENAME, user_home) as acquired:
        assert acquired
        obsolete = [
            name for name in LOCK_FILENAMES
            if name not in files and any(lock in files for lock in LOCK_FILENAMES)
            and ((root / name).exists() or (root / name).is_symlink())
        ]
        original = {}
        conflicts = []
        for name in [*files, *obsolete]:
            path = _inside(root, name)
            if path.exists() and not path.is_file():
                raise NodePhellError(f"configuration destination is not a file: {path}")
            old = (_read(path), path.stat().st_mode & 0o777) if path.exists() else None
            original[name] = old
            changed = name in obsolete or old is None or len(old[0]) != files[name]["size"] or _digest(old[0]) != files[name]["sha256"]
            if old is not None and changed:
                conflicts.append(name)
            action = "Remove obsolete lock" if name in obsolete else "Replace original" if old and changed else "Keep" if old else "Create"
            announce(f"{action}: {path}")
        if conflicts and not replace:
            raise NodePhellError("existing files differ: " + ", ".join(conflicts), guidance="Review the configuration, then use --replace to allow replacement of these originals.")
        if confirm is None or not confirm():
            announce("Import cancelled; project files were not changed.")
            return None

        def recheck() -> None:
            for name, old in original.items():
                path = _inside(root, name)
                current = (_read(path), path.stat().st_mode & 0o777) if path.exists() else None
                if current != old:
                    raise NodePhellError("project files changed while reviewing the import; review a fresh plan")

        recheck()
        # The backup decision concerns only originals that will actually change.
        # Both confirmations and any requested backup precede payload retrieval.
        keep_backup = False
        if conflicts:
            keep_backup = confirm_backup() if confirm_backup is not None else backup
            recheck()
        if keep_backup:
            internal = root / ".nodephell"
            if internal.is_symlink() or (internal / "catalogue-backups").is_symlink():
                raise NodePhellError("refusing a symlinked catalogue backup directory")
            backup_directory = internal / "catalogue-backups" / uuid.uuid4().hex
            backup_directory.mkdir(parents=True)
            for name in conflicts:
                old = original[name]
                saved = backup_directory / name
                saved.parent.mkdir(parents=True, exist_ok=True)
                saved.write_bytes(old[0])
                saved.chmod(old[1])
            _atomic(backup_directory / "manifest.json", _json({"configuration": entry["id"], "created": [name for name, old in original.items() if old is None]}))
            announce(f"Original files backed up to: {backup_directory}")

        payload = {}
        for name, file in files.items():
            old = original[name]
            # An identical existing file already satisfies the catalogue hash.
            contents = old[0] if old is not None and len(old[0]) == file["size"] and _digest(old[0]) == file["sha256"] else collection.file(entry, file, offline=offline)
            payload[name] = (contents, file.get("executable", False))
            if name.endswith(".toml"):
                try:
                    tomllib.loads(contents.decode())
                except (ValueError, UnicodeError) as error:
                    raise NodePhellError(f"configuration has invalid TOML: {name}") from error
        _check_requirement_inputs(root, payload)
        recheck()
        changed = []
        try:
            for name, (contents, executable) in payload.items():
                path = _inside(root, name)
                if original[name] is not None and original[name][0] == contents:
                    continue
                changed.append(name)
                _atomic(path, contents)
                path.chmod(0o755 if executable else 0o644)
            for name in obsolete:
                changed.append(name)
                _inside(root, name).unlink()
        except (OSError, NodePhellError, KeyboardInterrupt) as error:
            for name in reversed(changed):
                path = _inside(root, name)
                old = original[name]
                if old is None:
                    path.unlink(missing_ok=True)
                else:
                    _atomic(path, old[0])
                    path.chmod(old[1])
            raise NodePhellError(f"configuration import failed; restored project files: {error}") from error
    announce(f"Imported {entry['id']} into {root}")
    announce("No scripts were run and no packages were installed.")
    return root


def _check_requirement_inputs(root: Path, payload: dict) -> None:
    """Check locked profile includes against supplied and retained upstream files."""
    active, visited = set(), set()

    def visit(name: str) -> None:
        relative_path(name)
        if name in active:
            raise NodePhellError(f"requirements include cycle in configuration: {name}")
        if name in visited:
            return
        active.add(name)
        if name in payload:
            contents = payload[name][0]
        else:
            path = _inside(root, name)
            if not path.is_file():
                raise NodePhellError(f"configuration requires an upstream file not supplied here: {name}")
            contents = _read(path)
        try:
            logical = contents.decode("utf-8").replace("\\\r\n", "").replace("\\\n", "")
            for line in logical.splitlines():
                nested = _requirements_include(shlex.split(line, comments=True))
                if nested is None:
                    continue
                candidate = root / PurePosixPath(name).parent / nested
                normalized = os.path.normpath(str(PurePosixPath(name).parent / nested))
                relative_path(normalized)
                if candidate.resolve(strict=False) != root / normalized:
                    raise NodePhellError("requirements includes must remain inside the project without symlinks")
                visit(normalized)
        except (ValueError, UnicodeError) as error:
            raise NodePhellError(f"invalid requirements input {name}: {error}") from error
        active.remove(name)
        visited.add(name)

    for name in LOCK_FILENAMES:
        if name not in payload:
            continue
        data = tomllib.loads(payload[name][0].decode())
        if data.get("lock-version") != "1.0":
            raise NodePhellError(f"unsupported lock version in {name}")
        _locked_packages(data, Path(name))
        source = _nodephell_table(data, Path(name)).get("source", {})
        if not isinstance(source, dict) or not isinstance(source.get("requirements", []), list):
            raise NodePhellError(f"invalid requirements profile in {name}")
        for relative in source.get("requirements", []):
            visit(relative_path(relative))


def export_configuration(
    start: Path, repository: Path, *, project_name: str | None = None,
    version: str | None = None, configuration: str | None = None,
    upstream: str | None = None, tested_versions: tuple[str, ...] = (),
    notes: str = "", include: tuple[str, ...] = (), metadata_file: Path | None = None,
    omit_project: bool = False, target_directory: str | None = None,
) -> Path:
    identity = identify_project(start)
    # Export from the selected dependency directory, not necessarily the Git root.
    root = discover_project(start.expanduser().resolve()) or start.expanduser().resolve()
    project = load_project(root)
    preset = metadata_file.expanduser().resolve() if metadata_file is not None else _inside(root, "nodephell-share.toml")
    metadata = _descriptor(preset) if metadata_file is not None or preset.exists() else {}
    hints = metadata.get("collection", {})
    if target_directory is None:
        if "target-directory" in metadata:
            target_directory = metadata["target-directory"]
        else:
            try:
                relative = root.relative_to(identity.root).as_posix()
                target_directory = "" if relative == "." else relative
            except ValueError:
                target_directory = ""
    platforms = metadata.get("platforms")
    if platforms is None:
        platforms = [detected_platform(project.runtime_artifact.platform if project.runtime_artifact else None)]
    if not isinstance(platforms, list) or not platforms or not all(isinstance(item, str) and item for item in platforms):
        raise NodePhellError("platforms must be a nonempty list in contribution metadata")
    configuration = configuration or hints.get("configuration") or platforms[0]
    if project.local_projects or (not omit_project and (any(source.path is not None for source in project.package_sources) or project.application)):
        raise NodePhellError("export of configurations with local source projects or adapter code requires a separately prepared contribution")
    recorded_versions = metadata.get("tested-versions", [])
    version_label = version or hints.get("version") or identity.version or (recorded_versions[0] if recorded_versions else "unversioned")
    identifier = "/".join((project_name or hints.get("project-name") or normalize_name(identity.name), version_label, configuration))
    if len(relative_path(identifier).split("/")) != 3:
        raise NodePhellError("project, version, and configuration names must each be one path segment")
    if target_directory:
        relative_path(target_directory)
    destination = _inside(repository.expanduser().resolve(), "projects/" + identifier)
    if destination.exists():
        raise NodePhellError(f"configuration already exists: {destination}")
    declared = metadata.get("files")
    if declared is not None and (not isinstance(declared, dict) or not all(isinstance(value, str) for value in declared.values())):
        raise NodePhellError("invalid contribution [files] table")
    destinations = dict(declared or {})
    names = set(include)
    if names.intersection({"README.md", DESCRIPTOR, *CONTRIBUTION_REPORTS}):
        raise NodePhellError("README.md, configuration.toml, and contribution-review files are generated by export; use --notes for instructions")
    if declared is None and not omit_project and (root / "pyproject.toml").is_file():
        names.add("pyproject.toml")
    lock = project_lock_path(root)
    if declared is None and lock.is_file():
        names.add(lock.name)
    if declared is None:
        names.update(record["path"] for record in _requirement_file_fingerprints(root, project.requirement_files))
    for name in names:
        destinations.setdefault(name, name)
    if not destinations:
        raise NodePhellError("project has no dependency inputs to export")
    if {"README.md", DESCRIPTOR, *CONTRIBUTION_REPORTS}.intersection(destinations):
        raise NodePhellError("README.md, configuration.toml, and contribution-review files are generated by export")
    payload = {
        relative_path(name): (_read(_inside(root, destination)), _inside(root, destination).stat().st_mode & 0o111 != 0)
        for name, destination in destinations.items()
    }
    notes = notes or metadata.get("notes", "")
    changes = _git(identity.root, "diff", "--name-only", "HEAD").splitlines() if identity.commit else []
    dirty = bool(changes)
    commits = metadata.get("tested-commits", [identity.commit] if identity.commit and not dirty else [])
    versions = list(tested_versions) if tested_versions else metadata.get("tested-versions", [identity.version] if identity.version and not dirty else [])
    if version and not versions and not dirty:
        versions = [version]
    if dirty and "tested-commits" not in metadata:
        notes = (notes + "\nWorking checkout has tracked changes; the base revision and changed paths are recorded separately.").strip()
    # Secrets and machine paths need review before sharing; do not rewrite locked
    # hashes or pretend a modified configuration retains its prior validation.
    for name, (contents, _) in payload.items():
        text = contents.decode("utf-8", errors="replace")
        if re.search(r"(?:/home/|/Users/|[A-Za-z]:\\Users\\|https?://[^\s/]+@)", text):
            raise NodePhellError(f"export contains personal paths or embedded credentials in {name}; sanitize the project input first")
    destination.parent.mkdir(parents=True, exist_ok=True)
    staging = Path(tempfile.mkdtemp(prefix=".configuration-", dir=destination.parent))
    try:
        for name, (contents, executable) in payload.items():
            path = _inside(staging, name)
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(contents)
            path.chmod(0o755 if executable else 0o644)
        source = upstream or metadata.get("upstream") or identity.upstream
        if source and not upstream_identity(source):
            raise NodePhellError("export requires a shareable upstream URL; pass --upstream https://...")
        if source:
            # Convert common Git remotes into shareable HTTPS project links.
            source = "https://" + upstream_identity(source)
        lines = [
            "schema-version = 1", f"upstream = {json.dumps(source)}",
            f"summary = {json.dumps(metadata.get('summary', identity.name + ' dependency configuration'))}",
            f"notes = {json.dumps(notes)}",
            f"target-directory = {json.dumps(target_directory)}",
            f"tested-versions = {json.dumps(versions)}",
            f"tested-commits = {json.dumps(commits)}",
            f"source-commit = {json.dumps(identity.commit)}",
            f"working-tree-changes = {json.dumps(changes)}",
            f"platforms = {json.dumps(platforms)}",
            "", "[files]", *[f"{json.dumps(name)} = {json.dumps(destinations[name])}" for name in sorted(payload)],
        ]
        output_metadata = tomllib.loads("\n".join(lines))
        _check_publication_metadata(output_metadata, staging / DESCRIPTOR)
        for name, (contents, _) in payload.items():
            _check_published_input(destinations[name], contents, output_metadata, staging / DESCRIPTOR)
        entry_metadata = {key: value for key, value in output_metadata.items() if key not in {"schema-version", "files"}}
        entry = {
            "id": identifier, "directory": "projects/" + identifier, **entry_metadata,
            "files": [
                {"path": name, "destination": destinations[name], "sha256": _digest(contents),
                 "size": len(contents), "executable": executable}
                for name, (contents, executable) in sorted(payload.items())
            ],
        }
        validate_catalogue({"schema-version": 1, "entries": [entry]})
        (staging / DESCRIPTOR).write_text("\n".join(lines) + "\n", encoding="utf-8")
        (staging / "README.md").write_text(
            f"# {identity.name} — {configuration}\n\n"
            f"Upstream: {source or 'Record the upstream project URL.'}\n\n"
            "Shared as a working dependency configuration. Contribute only after running the application.\n\n"
            f"Recorded versions: {', '.join(versions) or 'not recorded'}\n\n"
            f"Recorded commits: {', '.join(commits) or 'not recorded'}\n\n"
            f"Checkout base commit: {identity.commit or 'not recorded'}\n\n"
            f"Modified tracked files: {', '.join(changes) or 'none recorded'}\n\n"
            f"Dependency directory: {target_directory or 'checkout root'}\n\n"
            f"{notes}\n\nCopy the declared files into the project, preserving existing upstream files\n"
            "that are not supplied here. Review additional steps before running NodePhell.\n\n"
            "## Before sharing\n\n"
            "Read [contribution-review.md](contribution-review.md) for the generated source inventory. "
            "The matching JSON file includes project metadata, file hashes, and dependency-source details. "
            "These reports were prepared offline and grant no approvals. Include them when contributing "
            "this directory; maintainers regenerate their own verification before accepting it.\n",
            encoding="utf-8",
        )
        # Prepare contributor evidence inside the atomic export staging area.
        # Reports are never dependency inputs and cannot approve a contribution.
        from .source_review import contribution_review, markdown_report
        report = contribution_review(staging, entry)
        (staging / CONTRIBUTION_REPORTS[0]).write_bytes(_json(report))
        (staging / CONTRIBUTION_REPORTS[1]).write_text(markdown_report(report), encoding="utf-8")
        if destination.exists():
            raise NodePhellError(f"configuration appeared during export: {destination}")
        staging.rename(destination)
    finally:
        if staging.exists():
            shutil.rmtree(staging)
    return destination
