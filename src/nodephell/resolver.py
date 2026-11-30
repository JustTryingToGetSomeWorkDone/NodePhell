# SPDX-License-Identifier: GPL-3.0-only

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import tempfile
from urllib.parse import unquote, urlsplit

from .activity import working
from .errors import NodePhellError
from .metadata import (
    HostArtifact,
    NODEPHELL_LOCK_FILENAME,
    PackageArtifact,
    PackagePin,
    PackageRequirement,
    PackageSource,
    Project,
    STANDARD_LOCK_FILENAME,
    normalize_name,
    project_lock_path,
    project_definition_fingerprint,
)
from .runtime import (
    Runtime,
    native_build_failure_guidance,
    runtime_build_environment,
)
from .vcs import GitArtifact


@dataclass(frozen=True)
class ResolvedPackage:
    pin: PackagePin
    filename: str
    url: str
    hashes: tuple[tuple[str, str], ...]
    vcs: GitArtifact | None = None


_SOURCE_SECTION = re.compile(
    r"(?ms)^\[tool\.nodephell\.source\]\n.*?(?=^\[|\Z)"
)
_SELECTION_SECTION = re.compile(
    r"(?ms)^\[tool\.nodephell\.selection\]\n.*?(?=^\[|\Z)"
)


def resolve_and_write_lock(
    project: Project,
    runtime: Runtime,
    host_artifact: HostArtifact | None = None,
    progress: Callable[[str], None] | None = None,
) -> Path:
    if project.metadata_file.name != "pyproject.toml":
        return project.metadata_file
    packages, local_projects = _resolve(project, runtime, progress)
    return _write_lock(
        project,
        packages,
        runtime,
        host_artifact,
        local_projects,
    )


def _resolve(
    project: Project,
    runtime: Runtime,
    progress: Callable[[str], None] | None = None,
) -> tuple[tuple[ResolvedPackage, ...], tuple[Path, ...]]:
    _validate_selected_options(project)
    root_request = None
    if project.requirement_files and (
        project.selected_extras or project.selected_groups
    ):
        raise NodePhellError(
            "a replacement requirements profile cannot be combined with "
            "project extras or dependency groups"
        )
    if project.selected_extras:
        if not project.has_build_system or project.name is None:
            raise NodePhellError(
                "project extras require a named project with [build-system]"
            )
        root_request = f".[{','.join(project.selected_extras)}]"
        requirements = [root_request]
    elif project.dynamic_dependencies:
        if not project.has_build_system or project.name is None:
            raise NodePhellError(
                "dynamic project dependencies require a named project with "
                "[build-system]"
            )
        root_request = "."
        requirements = [root_request]
    else:
        requirements = (
            []
            if project.replace_requirements
            else _resolver_requirements(project)
        )
    if not project.replace_requirements:
        requirements.extend(_selected_group_requirements(project))
    if not requirements:
        requirements = [
            f"{package.name}=={package.version}" for package in project.packages
        ]
    requirement_file_arguments = [
        argument
        for relative in project.requirement_files
        for argument in ("-r", str((project.root / relative).resolve()))
    ]
    if not requirements and not requirement_file_arguments:
        return (), ()
    environment = runtime_build_environment(runtime)
    environment.pop("PYTHONPATH", None)
    environment.pop("PYTHONHOME", None)

    with tempfile.TemporaryDirectory(prefix="nodephell-resolve-") as temporary:
        report = Path(temporary) / "report.json"
        target = Path(temporary) / "target"
        command = [
            str(runtime.executable),
            "-I",
            "-m",
            "pip",
            "install",
            "--dry-run",
            "--ignore-installed",
            "--target",
            str(target),
            "--disable-pip-version-check",
            "--no-input",
            "--report",
            str(report),
            *_index_arguments(project),
            *requirement_file_arguments,
            *requirements,
        ]
        with working(
            progress,
            "Resolving the complete dependency closure with stock pip",
        ):
            try:
                result = subprocess.run(
                    command,
                    cwd=project.root,
                    env=environment,
                    check=False,
                    stdout=subprocess.PIPE,
                    stderr=subprocess.STDOUT,
                    text=True,
                )
            except OSError as error:
                raise NodePhellError(
                    f"cannot run pip resolver with {runtime.executable}: {error}"
                ) from error
        if result.returncode != 0:
            message = (
                f"stock pip could not resolve the project "
                f"(exit status {result.returncode})"
            )
            details = (result.stdout or "").strip()
            guidance = None
            if details:
                guidance = (
                    native_build_failure_guidance(details)
                    or _external_requirement_guidance(details)
                )
                message += f":\n{_bounded_pip_output(details)}"
            if guidance is None and project.replace_requirements:
                guidance = _replacement_profile_guidance(project)
            raise NodePhellError(message, guidance=guidance)
        try:
            with report.open(encoding="utf-8") as file:
                data = json.load(file)
        except (OSError, json.JSONDecodeError) as error:
            raise NodePhellError(
                f"cannot read pip resolution report: {error}"
            ) from error
    packages, local_projects = _parse_report(
        data,
        project.root if root_request is not None else None,
        project.name if root_request is not None else None,
        tuple(
            source
            for source in project.package_sources
            if source.path is not None
        ),
        project.root,
        lambda name, url, artifact: _recover_artifact_sha256(
            runtime,
            environment,
            project.root,
            name,
            url,
            artifact,
            progress,
        ),
    )
    resolved = {
        normalize_name(package.pin.name): package.pin.version
        for package in packages
    }
    for requirement in (() if project.replace_requirements else project.requirements):
        local_sources = tuple(
            source
            for source in project.package_sources
            if source.path is not None
            and source.name == normalize_name(requirement.name)
        )
        if (
            requirement.marker is None
            and normalize_name(requirement.name) not in resolved
            and not local_sources
        ):
            raise NodePhellError(
                f"pip report omitted the requested release "
                f"{requirement.text}"
            )
        for source in local_sources:
            assert source.path is not None
            if (
                requirement.marker is None
                and source.marker is None
                and source.path not in local_projects
            ):
                raise NodePhellError(
                    f"pip report omitted local source project "
                    f"{source.path} for {requirement.name}"
                )
    return packages, local_projects


def _resolver_requirements(project: Project) -> list[str]:
    result: list[str] = []
    path_sources: dict[str, list[PackageSource]] = {}
    for source in project.package_sources:
        if source.path is not None:
            path_sources.setdefault(source.name, []).append(source)
    for requirement in project.requirements:
        sources = path_sources.get(normalize_name(requirement.name), [])
        if not sources:
            result.append(requirement.text)
            continue
        if requirement.url is not None:
            raise NodePhellError(
                f"requirement {requirement.text!r} has both a direct URL and "
                "a uv path source"
            )
        for source in sources:
            assert source.path is not None
            marker = _combined_marker(requirement.marker, source.marker)
            direct = PackageRequirement(
                requirement.name,
                requirement.extras,
                marker=marker,
                url=(project.root / source.path).resolve().as_uri(),
            )
            result.append(direct.text)
    return result


def _combined_marker(first: str | None, second: str | None) -> str | None:
    if first is None:
        return second
    if second is None:
        return first
    return f"({first}) and ({second})"


def _index_arguments(project: Project) -> list[str]:
    arguments: list[str] = []
    for index in project.package_indexes:
        arguments.extend(("--extra-index-url", index.url))
    return arguments


def rewrite_lock_selection(project: Project) -> Path:
    """Update only option identity in an otherwise unchanged generated lock."""
    path = project_lock_path(project.root)
    try:
        text = path.read_text(encoding="utf-8")
    except (OSError, UnicodeError) as error:
        raise NodePhellError(f"cannot read {path}: {error}") from error
    source_lines = [
        "[tool.nodephell.source]",
        f"fingerprint = {_toml_string(project_definition_fingerprint(project))}",
    ]
    if project.requirement_files:
        source_lines.extend(
            (
                "requirements = "
                + _toml_array(
                    tuple(path.as_posix() for path in project.requirement_files)
                ),
                "replace-dependencies = "
                + str(project.replace_requirements).lower(),
            )
        )
    if project.local_projects:
        source_lines.append(
            "local-projects = "
            + _toml_array(
                tuple(path.as_posix() for path in project.local_projects)
            )
        )
    source = "\n".join(source_lines) + "\n\n"
    text, source_count = _SOURCE_SECTION.subn(source, text, count=1)
    if source_count != 1:
        raise NodePhellError(
            f"cannot update options in non-generated project lock: {path}"
        )
    text, selection_count = _SELECTION_SECTION.subn("", text, count=1)
    if selection_count > 1:
        raise NodePhellError(f"invalid project option selection in {path}")
    if project.selected_extras or project.selected_groups:
        selection = (
            "[tool.nodephell.selection]\n"
            f"extras = {_toml_array(project.selected_extras)}\n"
            f"groups = {_toml_array(project.selected_groups)}\n\n"
        )
        source_end = text.index(source) + len(source)
        text = text[:source_end] + selection + text[source_end:]
    _write_lock_text(path, text)
    return path


def _bounded_pip_output(value: str, limit: int = 4000) -> str:
    routine_prefixes = (
        "Collecting ",
        "Downloading ",
        "Using cached ",
        "Requirement already satisfied:",
        "Installing build dependencies:",
    )
    useful = [
        line
        for line in value.splitlines()
        if not line.strip().startswith(routine_prefixes)
    ]
    result = "\n".join(useful).strip()
    if len(result) <= limit:
        return result
    return "...\n" + result[-limit:]


def _external_requirement_guidance(value: str) -> str | None:
    match = re.search(
        r"Error:\s+(?P<package>[A-Za-z0-9_.-]+).*?"
        r"cannot be built without\s+(?P<program>[A-Za-z0-9_.+-]+)\s+"
        r"in (?:the )?PATH",
        value,
        flags=re.IGNORECASE,
    )
    if match is None:
        return None
    package = match.group("package")
    program = match.group("program")
    return (
        f"The Python package {package} requires an external program named "
        f"{program!r}, but that command was not found. External programs are "
        "separate system software rather than Python packages, so NodePhell "
        "cannot determine or install the correct operating-system package. "
        "If you need this option, use your system software manager to find "
        f"and install a package providing {program!r}, then run "
        '"nodephell options" again. '
        f"Otherwise, deselect the option that adds {package}. If you are "
        f"unsure which package is adding {package}, attempt adding one "
        "package at a time."
    )


def _replacement_profile_guidance(project: Project) -> str:
    names = ", ".join(path.as_posix() for path in project.requirement_files)
    return (
        f"The selected replacement profile ({names}) is the project's complete "
        "dependency declaration for this lock. Add any prerequisite, "
        "platform-specific, or local packages to that project file using "
        "machine-readable requirement entries, then run Nodephell again. "
        "Nodephell does not execute separate pip commands or infer active "
        "dependencies from comments and installation prose."
    )


def _validate_selected_options(project: Project) -> None:
    extras = {option.name for option in project.optional_dependencies}
    groups = {option.name for option in project.dependency_groups}
    missing_extra = next(
        (name for name in project.selected_extras if name not in extras),
        None,
    )
    if missing_extra is not None:
        raise NodePhellError(f"project does not declare extra {missing_extra!r}")
    missing_group = next(
        (name for name in project.selected_groups if name not in groups),
        None,
    )
    if missing_group is not None:
        raise NodePhellError(
            f"project does not declare dependency group {missing_group!r}"
        )


def _selected_group_requirements(project: Project) -> list[str]:
    groups = {group.name: group for group in project.dependency_groups}
    requirements: list[str] = []
    active: set[str] = set()

    def include(name: str) -> None:
        if name in active:
            raise NodePhellError(
                f"dependency groups contain an include cycle at {name!r}"
            )
        active.add(name)
        group = groups[name]
        requirements.extend(group.requirements)
        for included in group.includes:
            include(included)
        active.remove(name)

    for name in project.selected_groups:
        include(name)
    return requirements


def _parse_report(
    data: object,
    source_root: Path | None = None,
    source_name: str | None = None,
    local_sources: tuple[PackageSource, ...] = (),
    project_root: Path | None = None,
    recover_sha256: Callable[[str, str, str], str] | None = None,
) -> tuple[tuple[ResolvedPackage, ...], tuple[Path, ...]]:
    if not isinstance(data, dict) or not isinstance(data.get("install"), list):
        raise NodePhellError("pip returned an invalid resolution report")
    packages: dict[str, ResolvedPackage] = {}
    found_source = False
    selected_local: set[Path] = set()
    for entry in data["install"]:
        if not isinstance(entry, dict):
            raise NodePhellError("pip returned an invalid package report entry")
        metadata = entry.get("metadata")
        download = entry.get("download_info")
        if not isinstance(metadata, dict) or not isinstance(download, dict):
            raise NodePhellError("pip report omitted package metadata or artifact")
        name = metadata.get("name")
        version = metadata.get("version")
        url = download.get("url")
        if not all(isinstance(value, str) for value in (name, version, url)):
            raise NodePhellError("pip report contained an invalid package identity")
        if source_root is not None and source_name is not None and (
            _is_source_project(url, name, source_root, source_name)
        ):
            found_source = True
            continue
        matched_local = next(
            (
                source
                for source in local_sources
                if source.path is not None
                and project_root is not None
                and _is_source_project(
                    url,
                    name,
                    project_root / source.path,
                    source.name,
                )
            ),
            None,
        )
        if matched_local is not None:
            assert matched_local.path is not None
            selected_local.add(matched_local.path)
            continue
        pin = PackagePin(name, version)
        if "vcs_info" in download:
            source = GitArtifact.from_report(download)
            package = ResolvedPackage(pin, source.name, source.url, (), source)
            normalized = normalize_name(name)
            previous = packages.get(normalized)
            if previous is not None and previous != package:
                raise NodePhellError(f"pip resolved conflicting sources for {name}")
            packages[normalized] = package
            continue
        parsed_url = urlsplit(url)
        if (
            parsed_url.scheme != "https"
            or parsed_url.username is not None
            or parsed_url.password is not None
        ):
            raise NodePhellError(
                f"refusing to lock non-HTTPS or credential-bearing artifact "
                f"URL for {name}"
            )
        artifact = Path(unquote(parsed_url.path)).name
        if not artifact:
            raise NodePhellError(f"pip report omitted the filename for {name}")
        hashes = _report_hashes(download.get("archive_info"))
        if "sha256" not in dict(hashes) and recover_sha256 is not None:
            hashes = tuple(
                sorted((*hashes, ("sha256", recover_sha256(name, url, artifact))))
            )
        PackageArtifact(
            "wheel" if artifact.endswith(".whl") else "sdist",
            artifact,
            url,
            hashes,
        )
        package = ResolvedPackage(pin, artifact, url, hashes)
        normalized = normalize_name(name)
        previous = packages.get(normalized)
        if previous is not None and previous != package:
            raise NodePhellError(
                f"pip resolved conflicting versions or sources for {name}"
            )
        packages[normalized] = package
    if source_root is not None and not found_source:
        raise NodePhellError("pip report omitted the selected source project")
    return (
        tuple(packages[name] for name in sorted(packages)),
        tuple(sorted(selected_local, key=lambda path: path.as_posix())),
    )


def _recover_artifact_sha256(
    runtime: Runtime,
    environment: dict[str, str],
    project_root: Path,
    package_name: str,
    url: str,
    artifact: str,
    progress: Callable[[str], None] | None = None,
) -> str:
    """Download an exact resolved artifact when its index omitted a hash."""
    with tempfile.TemporaryDirectory(prefix="nodephell-hash-") as temporary:
        destination = Path(temporary)
        command = [
            str(runtime.executable),
            "-I",
            "-m",
            "pip",
            "download",
            "--no-deps",
            "--dest",
            str(destination),
            "--disable-pip-version-check",
            "--no-input",
            url,
        ]
        with working(
            progress,
            f"Downloading {package_name} to compute its missing SHA-256",
        ):
            try:
                result = subprocess.run(
                    command,
                    cwd=project_root,
                    env=environment,
                    check=False,
                    stdout=subprocess.PIPE,
                    stderr=subprocess.STDOUT,
                    text=True,
                )
            except OSError as error:
                raise NodePhellError(
                    f"cannot download {package_name} to compute its SHA-256: "
                    f"{error}"
                ) from error
        if result.returncode != 0:
            details = (result.stdout or "").strip()
            message = (
                f"stock pip could not download {artifact!r} to compute its "
                f"missing SHA-256 (exit status {result.returncode})"
            )
            if details:
                message += f":\n{_bounded_pip_output(details)}"
            raise NodePhellError(message)
        downloaded = destination / artifact
        if not downloaded.is_file():
            files = tuple(
                path.name for path in destination.iterdir() if path.is_file()
            )
            found = ", ".join(repr(name) for name in sorted(files)) or "no files"
            raise NodePhellError(
                f"stock pip downloaded {found} while hashing {package_name}; "
                f"expected {artifact!r}"
            )
        digest = hashlib.sha256()
        with downloaded.open("rb") as file:
            for chunk in iter(lambda: file.read(1024 * 1024), b""):
                digest.update(chunk)
        return digest.hexdigest()


def _is_source_project(
    url: str,
    name: str,
    source_root: Path,
    source_name: str,
) -> bool:
    if normalize_name(name) != normalize_name(source_name):
        return False
    parsed = urlsplit(url)
    if parsed.scheme == "file":
        try:
            return Path(unquote(parsed.path)).resolve() == source_root.resolve()
        except OSError:
            return False
    return False


def _report_hashes(archive_info: object) -> tuple[tuple[str, str], ...]:
    if not isinstance(archive_info, dict):
        return ()
    hashes = archive_info.get("hashes")
    if isinstance(hashes, dict):
        result = [
            (algorithm, digest)
            for algorithm, digest in hashes.items()
            if isinstance(algorithm, str) and isinstance(digest, str)
        ]
        return tuple(sorted(result))
    legacy = archive_info.get("hash")
    if isinstance(legacy, str) and "=" in legacy:
        algorithm, digest = legacy.split("=", 1)
        return ((algorithm, digest),)
    return ()


def _write_lock(
    project: Project,
    packages: tuple[ResolvedPackage, ...],
    runtime: Runtime,
    host_artifact: HostArtifact | None = None,
    local_projects: tuple[Path, ...] = (),
) -> Path:
    custom = runtime.artifact is not None or project.host is not None
    path = project.root / (
        NODEPHELL_LOCK_FILENAME if custom else STANDARD_LOCK_FILENAME
    )
    obsolete = project.root / (
        STANDARD_LOCK_FILENAME if custom else NODEPHELL_LOCK_FILENAME
    )
    lines = [
        'lock-version = "1.0"',
        'created-by = "nodephell"',
    ]
    locked_python = project.requires_python if custom else f"=={runtime.version}"
    if locked_python:
        lines.append(f"requires-python = {_toml_string(locked_python)}")
    if not packages:
        lines.append("packages = []")
    lines.extend(
        (
            "",
            "[tool.nodephell.source]",
            (
                "fingerprint = "
                f"{_toml_string(project_definition_fingerprint(project))}"
            ),
        )
    )
    if project.requirement_files:
        lines.append(
            "requirements = "
            + _toml_array(
                tuple(path.as_posix() for path in project.requirement_files)
            ),
        )
        lines.append(
            f"replace-dependencies = {str(project.replace_requirements).lower()}",
        )
    if local_projects:
        lines.append(
            "local-projects = "
            + _toml_array(tuple(path.as_posix() for path in local_projects)),
        )
    lines.append("")
    if project.selected_extras or project.selected_groups:
        lines.extend(
            (
                "[tool.nodephell.selection]",
                f"extras = {_toml_array(project.selected_extras)}",
                f"groups = {_toml_array(project.selected_groups)}",
                "",
            )
        )
    if runtime.artifact is not None:
        artifact = runtime.artifact
        lines.extend(
            (
                "[tool.nodephell.runtime]",
                f"implementation = {_toml_string(artifact.implementation)}",
                f"version = {_toml_string(artifact.version)}",
                f"platform = {_toml_string(artifact.platform)}",
                f"name = {_toml_string(artifact.name)}",
                f"url = {_toml_string(artifact.url)}",
                "",
                "[tool.nodephell.runtime.hashes]",
            )
        )
        for algorithm, digest in artifact.hashes:
            lines.append(
                f"{_toml_string(algorithm)} = {_toml_string(digest)}"
            )
        lines.append("")
    if project.host is not None:
        artifact = host_artifact or project.host_artifact
        lines.extend(
            (
                "[tool.nodephell.host]",
                f"kind = {_toml_string(project.host.kind)}",
            )
        )
        if project.host.requires is not None:
            lines.append(
                f"requires = {_toml_string(project.host.requires)}"
            )
        if artifact is not None:
            lines.extend(
                (
                    f"version = {_toml_string(artifact.version)}",
                    f"platform = {_toml_string(artifact.platform)}",
                    f"name = {_toml_string(artifact.name)}",
                    f"url = {_toml_string(artifact.url)}",
                    "",
                    "[tool.nodephell.host.hashes]",
                )
            )
            for algorithm, digest in artifact.hashes:
                lines.append(
                    f"{_toml_string(algorithm)} = {_toml_string(digest)}"
                )
        lines.append("")
    for package in packages:
        lines.extend(
            (
                "[[packages]]",
                f"name = {_toml_string(normalize_name(package.pin.name))}",
                f"version = {_toml_string(package.pin.version)}",
                "",
            )
        )
        if package.vcs is not None:
            source = package.vcs
            lines.extend((
                "[packages.vcs]",
                'type = "git"',
                f"url = {_toml_string(source.url)}",
                f"commit-id = {_toml_string(source.commit_id)}",
            ))
            if source.requested_revision is not None:
                lines.append(
                    f"requested-revision = {_toml_string(source.requested_revision)}"
                )
            if source.subdirectory is not None:
                lines.append(f"subdirectory = {_toml_string(source.subdirectory)}")
            lines.append("")
            continue
        kind = "wheels" if package.filename.endswith(".whl") else "sdist"
        heading = f"[[packages.{kind}]]" if kind == "wheels" else "[packages.sdist]"
        lines.extend(
            (
                heading,
                f"name = {_toml_string(package.filename)}",
                f"url = {_toml_string(package.url)}",
                "",
            )
        )
        if package.hashes:
            hash_heading = (
                "[packages.wheels.hashes]"
                if kind == "wheels"
                else "[packages.sdist.hashes]"
            )
            lines.append(hash_heading)
            for algorithm, digest in package.hashes:
                lines.append(
                    f"{_toml_string(algorithm)} = {_toml_string(digest)}"
                )
            lines.append("")

    result = _write_lock_text(path, "\n".join(lines))
    if obsolete.exists() or obsolete.is_symlink():
        try:
            obsolete.unlink()
        except OSError as error:
            raise NodePhellError(
                f"wrote {path}, but could not remove replaced lock "
                f"{obsolete}: {error}"
            ) from error
    return result


def _write_lock_text(path: Path, text: str) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary_name: str | None = None
    try:
        with tempfile.NamedTemporaryFile(
            "w",
            encoding="utf-8",
            dir=path.parent,
            prefix=f".{path.name}.",
            suffix=".tmp",
            delete=False,
        ) as temporary:
            temporary_name = temporary.name
            temporary.write(text)
        os.replace(temporary_name, path)
    except OSError as error:
        if temporary_name is not None:
            try:
                Path(temporary_name).unlink()
            except OSError:
                pass
        raise NodePhellError(f"cannot write {path}: {error}") from error
    return path


def _toml_string(value: str) -> str:
    return json.dumps(value, ensure_ascii=False)


def _toml_array(values: tuple[str, ...]) -> str:
    return "[" + ", ".join(_toml_string(value) for value in values) + "]"
