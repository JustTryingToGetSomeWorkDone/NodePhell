# SPDX-License-Identifier: GPL-3.0-only

"""Data-only collection source review. Never installs or fetches package code."""

from __future__ import annotations

from collections import Counter
import hashlib
import ipaddress
import json
from pathlib import Path, PurePosixPath
import posixpath
import re
import shlex
import time
import tomllib
from urllib.error import URLError
from urllib.parse import quote, unquote, urlsplit, urlunsplit
from urllib.request import HTTPRedirectHandler, Request, build_opener

from . import __version__
from .catalogue import DESCRIPTOR, _atomic, _inside, _json, _read, build_catalogue, relative_path
from .errors import NodePhellError
from .metadata import (
    LOCK_FILENAMES, _locked_host_artifact, _locked_packages, _locked_runtime,
    _nodephell_table, _requirements_include, normalize_name, parse_package_requirement,
)
from .runtime import data_root
from .vcs import GitArtifact, parse_git_requirement


POLICY_FILENAME = "source-policy.toml"
_HEX = re.compile(r"[0-9a-f]{64}")
_URL = re.compile(r"[A-Za-z][A-Za-z0-9+.-]*://[^\s'\"<>]+")


def load_policy(path: Path) -> dict:
    try:
        data = tomllib.loads(_read(path).decode("utf-8"))
    except (ValueError, UnicodeError) as error:
        raise NodePhellError("source review policy is not valid TOML") from error
    if (
        type(data.get("schema-version")) is not int or data["schema-version"] != 1
        or set(data) - {"schema-version", "verify-pypi", "review-source-builds", "approvals"}
    ):
        raise NodePhellError("unsupported source review policy")
    for key in ("verify-pypi", "review-source-builds"):
        if key in data and not isinstance(data[key], bool):
            raise NodePhellError(f"{key} must be true or false in the trusted policy")
    approvals = data.get("approvals", [])
    if not isinstance(approvals, list):
        raise NodePhellError("source approvals must be an array of tables")
    approved = {}
    for entry in approvals:
        if (
            not isinstance(entry, dict) or set(entry) - {"id", "reason", "subject"}
            or not isinstance(entry.get("id"), str) or _HEX.fullmatch(entry["id"]) is None
            or not isinstance(entry.get("reason"), str) or not entry["reason"].strip()
            or ("subject" in entry and not isinstance(entry["subject"], str))
            or entry["id"] in approved
        ):
            raise NodePhellError("each approval needs a unique exact review ID and a review reason")
        approved[entry["id"]] = entry["reason"]
    return {
        "verify-pypi": data.get("verify-pypi", True),
        "review-source-builds": data.get("review-source-builds", True),
        "approvals": approved,
    }


def public_url(value: str) -> str:
    """Remove credentials, queries, and local paths from reports."""
    try:
        parsed = urlsplit(value.removeprefix("git+"))
        if parsed.scheme == "file" or not parsed.hostname:
            return "<local or invalid source>"
        host = parsed.hostname
        if parsed.port:
            host += f":{parsed.port}"
        if parsed.scheme == "ssh" and parsed.username and parsed.password is None:
            host = parsed.username + "@" + host
        return urlunsplit((parsed.scheme, host, parsed.path, "", ""))
    except (ValueError, AttributeError):
        return "<invalid source>"


def unsafe_url(value: str, *, git: bool = False) -> bool:
    try:
        parsed = urlsplit(value)
        host = parsed.hostname
        if (
            not host or parsed.scheme not in ({"https", "ssh"} if git else {"https"})
            or parsed.password is not None or (parsed.username is not None and parsed.scheme != "ssh")
            or parsed.query or parsed.fragment
            or any(c.isspace() or ord(c) < 32 or ord(c) == 127 for c in unquote(value))
            or "\\" in unquote(value) or parsed.port == 0
            or host == "localhost" or host.endswith((".localhost", ".local"))
        ):
            return True
        try:
            return not ipaddress.ip_address(host).is_global
        except ValueError:
            return False
    except (ValueError, TypeError, AttributeError):
        return True


class _PyPIRedirects(HTTPRedirectHandler):
    def redirect_request(self, request, fp, code, msg, headers, newurl):
        parsed = urlsplit(newurl)
        if unsafe_url(newurl) or parsed.hostname != "pypi.org" or parsed.port not in (None, 443):
            raise NodePhellError("PyPI metadata redirected outside the trusted origin")
        return super().redirect_request(request, fp, code, msg, headers, newurl)


class PyPIRecords:
    """Cache release metadata from a fixed origin outside contribution files."""

    def __init__(self, cache: Path, *, offline: bool = False):
        self.cache, self.offline = cache, offline
        self.records = {}
        self.requests = 0
        self.bytes = 0

    def fetch(self, name: str, version: str) -> dict:
        if self.requests >= 250 or self.bytes >= 16 * 1024 * 1024:
            raise NodePhellError("source review metadata request budget exhausted")
        self.requests += 1
        url = f"https://pypi.org/pypi/{quote(name, safe='')}/{quote(version, safe='')}/json"
        request = Request(url, headers={"User-Agent": "NodePhell-source-review", "Accept": "application/json"})
        with build_opener(_PyPIRedirects()).open(request, timeout=20) as response:
            contents = response.read(4 * 1024 * 1024 + 1)
        self.bytes += len(contents)
        if len(contents) > 4 * 1024 * 1024:
            raise NodePhellError("PyPI release metadata exceeds the review limit")
        if self.bytes > 16 * 1024 * 1024:
            raise NodePhellError("source review metadata transfer budget exhausted")
        data = json.loads(contents)
        info = data.get("info", {})
        if normalize_name(info.get("name", "")) != name or info.get("version") != version:
            raise NodePhellError("PyPI metadata does not identify the requested release")
        urls = data.get("urls")
        if not isinstance(urls, list):
            raise NodePhellError("PyPI metadata has no release file list")
        return {
            "name": name, "version": version, "checked-at": time.time(),
            "files": [{
                "filename": file["filename"], "url": file["url"],
                "sha256": file.get("digests", {}).get("sha256"),
                "yanked": bool(file.get("yanked", False)),
            } for file in urls],
            "advisories": sorted({
                item["id"] for item in data.get("vulnerabilities", [])
                if isinstance(item, dict) and isinstance(item.get("id"), str)
            }),
        }

    def release(self, name: str, version: str) -> dict:
        name = normalize_name(name)
        key = (name, version)
        if key in self.records:
            return self.records[key]
        path = self.cache / (hashlib.sha256(_json(key)).hexdigest() + ".json")
        data = None
        if path.is_file():
            try:
                candidate = json.loads(_read(path))
                if (
                    candidate.get("name") == name and candidate.get("version") == version
                    and type(candidate.get("checked-at")) in (int, float)
                    and 0 <= time.time() - candidate["checked-at"] < 86400
                    and isinstance(candidate.get("files"), list)
                    and isinstance(candidate.get("advisories", []), list)
                ):
                    data = candidate
            except (ValueError, AttributeError, NodePhellError):
                pass
        if data is None:
            if self.offline:
                raise NodePhellError("no fresh cached PyPI release record")
            data = self.fetch(name, version)
            _atomic(path, _json(data))
        self.records[key] = data
        return data


class SourceReview:
    def __init__(self, policy: dict, records: PyPIRecords):
        self.policy, self.records = policy, records
        self.findings = {}

    def add(self, configuration: str, kind: str, facts: dict, reason: str, status: str = "needs-review") -> dict:
        identity = {"kind": kind, **facts}
        identifier = hashlib.sha256(json.dumps(identity, sort_keys=True, separators=(",", ":")).encode()).hexdigest()
        approval = self.policy["approvals"].get(identifier)
        if status == "needs-review" and approval:
            status = "approved"
        if identifier not in self.findings:
            self.findings[identifier] = {
                "id": identifier, "kind": kind, "status": status, "reason": reason,
                "facts": facts, "configurations": [],
                **({"approval-reason": approval} if status == "approved" else {}),
            }
        finding = self.findings[identifier]
        # Redaction can make two different input URLs share a public identity.
        # A safe occurrence must never conceal an unsafe occurrence of it.
        severity = {"verified-pypi": 0, "approved": 1, "needs-review": 2,
                    "verification-pending": 3, "rejected": 4}
        if severity[status] > severity[finding["status"]]:
            finding.update(status=status, reason=reason)
            finding.pop("approval-reason", None)
        if configuration not in finding["configurations"]:
            finding["configurations"].append(configuration)
        return finding

    def artifact(self, configuration: str, kind: str, name: str, version: str, artifact) -> None:
        git = isinstance(artifact, GitArtifact)
        facts = {"package": normalize_name(name), "version": version, "url": public_url(artifact.url)}
        facts.update({"commit": artifact.commit_id, "subdirectory": artifact.subdirectory or ""} if git else {"sha256": artifact.sha256, "filename": artifact.name})
        if unsafe_url(artifact.url, git=git):
            self.add(configuration, kind, facts, "insecure, credential-bearing, local, or ambiguous source URL", "rejected")
            return
        if git or kind != "package" or not self.policy["verify-pypi"]:
            self.add(configuration, kind, facts, "exact external source requires maintainer inspection")
        else:
            parsed = urlsplit(artifact.url)
            if parsed.hostname != "files.pythonhosted.org" or parsed.port not in (None, 443):
                self.add(configuration, kind, facts, "artifact is outside the verified PyPI origin")
            else:
                try:
                    release = self.records.release(name, version)
                    matches = [file for file in release["files"] if file.get("filename") == artifact.name and file.get("url") == artifact.url and file.get("sha256") == artifact.sha256]
                except (NodePhellError, OSError, URLError, ValueError, KeyError, TypeError, AttributeError):
                    self.add(configuration, kind, facts, "PyPI origin verification is unavailable or metadata is invalid", "verification-pending")
                else:
                    if not matches:
                        self.add(configuration, kind, facts, "package, version, filename, URL, and hash do not match the PyPI release record", "rejected")
                    else:
                        self.add(configuration, kind, facts, "exact artifact matches its PyPI release record; this is origin verification, not a malware verdict", "verified-pypi")
                        if matches[0].get("yanked"):
                            self.add(configuration, "yanked-artifact", facts, "PyPI marks this release file as yanked")
                        if release.get("advisories"):
                            self.add(configuration, "advisories", {**facts, "advisories": release["advisories"]}, "PyPI reports known vulnerability advisories for this release")
        if kind == "package" and self.policy["review-source-builds"] and (git or artifact.kind == "sdist"):
            self.add(configuration, "source-build", facts, "source builds execute build code and can request additional build dependencies")

    def document(self) -> dict:
        items = sorted(self.findings.values(), key=lambda item: (item["status"], item["kind"], item["id"]))
        for item in items:
            item["configurations"].sort()
        counts = dict(sorted(Counter(item["status"] for item in items).items()))
        return {
            "schema-version": 1,
            "passed": not any(item["status"] in {"needs-review", "verification-pending", "rejected"} for item in items),
            "human-merge-review-required": True,
            "counts": counts, "findings": items,
            "limits": [
                "Verifies declared origins, not whether code is free of malware or every package is necessary.",
                "No submitted package, script, build backend, Git repository, or external artifact is executed or fetched.",
                "Only fixed-origin PyPI release metadata may be fetched; artifact redirects are not probed.",
            ],
        }


def audit_sources(root: Path, *, policy_path: Path | None = None, cache: Path | None = None, offline: bool = False, records: PyPIRecords | None = None) -> dict:
    root = root.expanduser().resolve()
    policy = load_policy(policy_path or _inside(root, POLICY_FILENAME))
    review = SourceReview(policy, records or PyPIRecords(cache or data_root() / "catalogue/source-review/pypi", offline=offline))
    data = build_catalogue(root, write=False)
    for entry in data["entries"]:
        _inspect_configuration(review, entry, _inside(root, entry["directory"]))
    return review.document()


def _inspect_configuration(review: SourceReview, entry: dict, directory: Path) -> None:
    configuration = entry["id"]
    inputs = {file["destination"]: file for file in entry["files"] if file.get("destination") is not None}
    has_lock = False
    seen_requirements = set()
    for destination, file in sorted(inputs.items()):
        contents = _read(_inside(directory, file["path"]))
        digest = hashlib.sha256(contents).hexdigest()
        scope = {"file": destination, "sha256": digest}
        if Path(destination).name in LOCK_FILENAMES:
            has_lock = True
            try:
                lock = tomllib.loads(contents.decode("utf-8"))
                packages = _locked_packages(lock, Path(destination))
                runtime = _locked_runtime(lock, Path(destination))
                host = _locked_host_artifact(lock, Path(destination))
            except (NodePhellError, ValueError, TypeError, KeyError, AttributeError):
                review.add(configuration, "invalid-lock", scope, "invalid lock identity; run catalogue check", "rejected")
                continue
            for package in packages:
                if len(package.artifacts) != 1:
                    review.add(configuration, "invalid-lock", {**scope, "package": package.name, "version": package.version}, "package does not select one exact artifact or Git commit", "rejected")
                for artifact in package.artifacts:
                    review.artifact(configuration, "package", package.name, package.version, artifact)
            if runtime:
                review.artifact(configuration, "runtime", runtime.implementation, runtime.version, runtime)
            if host:
                review.artifact(configuration, "host", host.kind, host.version, host)
            try:
                source = _nodephell_table(lock, Path(destination)).get("source", {})
                requirements = source.get("requirements", [])
                if not isinstance(requirements, list):
                    raise ValueError("invalid requirements list")
                for name in requirements:
                    _scan_requirements(review, entry, directory, inputs, relative_path(name), seen_requirements)
            except (NodePhellError, ValueError, AttributeError, TypeError):
                review.add(configuration, "invalid-input", scope, "invalid locked requirements inputs", "rejected")
        elif Path(destination).name == "pyproject.toml":
            try:
                project = tomllib.loads(contents.decode("utf-8"))
                if "build-system" in project:
                    review.add(configuration, "build-system", scope, "supplied build backend and build requirements need code review")
                selected = {key: project[key] for key in ("project", "dependency-groups") if key in project}
                tools = project.get("tool", {})
                selected["tool"] = {key: tools[key] for key in ("uv", "poetry") if key in tools}
                if selected["tool"]:
                    review.add(configuration, "tool-settings", scope, "tool-specific source and resolution settings need inspection")
                _scan_values(review, configuration, selected, scope)
            except (ValueError, UnicodeError, TypeError, AttributeError):
                review.add(configuration, "invalid-input", scope, "invalid dependency declaration", "rejected")
        elif destination.endswith(('.txt', '.in')) and Path(destination).name.startswith(("requirements", "constraints")):
            _scan_requirements(review, entry, directory, inputs, destination, seen_requirements)
        else:
            review.add(configuration, "support-file", scope, "supplied support file needs manual inspection before publication")
    if not has_lock:
        review.add(configuration, "unlocked-configuration", {"files": sorted((name, file["sha256"]) for name, file in inputs.items())}, "no exact resolved lock is supplied; future resolved sources cannot be verified here")


class _UnverifiedPyPI:
    def release(self, name: str, version: str) -> dict:
        raise NodePhellError("origin verification is a separate maintainer check")


def contribution_review(directory: Path, entry: dict) -> dict:
    """Create an offline inventory for one export, without consulting approvals."""
    review = SourceReview({"verify-pypi": True, "review-source-builds": True, "approvals": {}}, _UnverifiedPyPI())
    _inspect_configuration(review, entry, directory)
    report = review.document()
    for finding in report["findings"]:
        if finding["status"] == "verification-pending":
            finding["reason"] = "declared PyPI-hosted artifact; online origin verification was not requested during export"
    report.update({
        "report-type": "contributor-inventory",
        "created-by": {"name": "nodephell", "version": __version__},
        "origin-verification": "not-performed",
        "configuration": {key: value for key, value in entry.items() if key not in {"files", "directory"}},
        "files": sorted(entry["files"] + [{
            "path": name, "destination": None, "sha256": hashlib.sha256(_read(directory / name)).hexdigest(),
            "size": (directory / name).stat().st_size, "executable": False,
        } for name in (DESCRIPTOR, "README.md")], key=lambda file: file["path"]),
    })
    return report


def _scan_values(review: SourceReview, configuration: str, value, scope: dict) -> None:
    if isinstance(value, str):
        matches = list(_URL.finditer(value))
        if re.search(r"\s@\s", value) and not matches:
            review.add(configuration, "invalid-source-reference", scope, "direct dependency reference has no supported HTTPS or Git source", "rejected")
        for match in matches:
            url = match.group().rstrip(",;")
            facts = {**scope, "url": public_url(url)}
            if url.startswith("git+"):
                try:
                    repository, requested, subdirectory = parse_git_requirement(url)
                    facts.update(url=public_url(repository), revision=requested or "", subdirectory=subdirectory or "")
                    unsafe = unsafe_url(repository, git=True)
                except NodePhellError:
                    unsafe = True
            else:
                unsafe = unsafe_url(url)
            parsed = urlsplit(url)
            if not unsafe and parsed.scheme == "https" and parsed.hostname == "pypi.org" and parsed.port in (None, 443) and parsed.path.rstrip("/") == "/simple":
                review.add(configuration, "source-reference", facts, "official PyPI index declaration; resolved artifacts are verified separately", "verified-pypi")
            else:
                review.add(configuration, "source-reference", facts, "dependency metadata refers to an external URL or index", "rejected" if unsafe else "needs-review")
    elif isinstance(value, list):
        for item in value:
            _scan_values(review, configuration, item, scope)
    elif isinstance(value, dict):
        for key, item in value.items():
            if key not in {"urls", "description", "readme", "license", "authors", "maintainers"}:
                _scan_values(review, configuration, item, scope)


def _scan_requirements(review: SourceReview, entry: dict, directory: Path, inputs: dict, destination: str, seen: set) -> None:
    if destination in seen:
        return
    seen.add(destination)
    file = inputs.get(destination)
    if file is None:
        review.add(entry["id"], "upstream-input", {
            "file": destination, "upstream": public_url(entry.get("upstream", "")),
            "revisions": sorted(entry.get("tested-commits", [])),
            "base": entry.get("source-commit", ""),
        }, "retained upstream requirements input is not supplied; inspect it at the recorded revision")
        return
    contents = _read(_inside(directory, file["path"]))
    scope = {"file": destination, "sha256": hashlib.sha256(contents).hexdigest()}
    try:
        logical = contents.decode("utf-8").replace("\\\r\n", "").replace("\\\n", "")
        for line in logical.splitlines():
            line = line.strip()
            if not line or line.startswith("#"):
                continue
            line = line.split(" #", 1)[0]
            parts = shlex.split(line)
            if any(part.split("=", 1)[0] == "--trusted-host" for part in parts):
                review.add(entry["id"], "unsafe-installer-option", scope, "requirements disable transport verification with --trusted-host", "rejected")
            if any(part in {"-e", "--editable"} or part.startswith("--editable=") for part in parts):
                review.add(entry["id"], "editable-input", scope, "editable requirements can execute retained local or external source code")
            for index, part in enumerate(parts):
                if part == "--find-links" or part.startswith("--find-links="):
                    value = part.partition("=")[2] if "=" in part else parts[index + 1] if index + 1 < len(parts) else ""
                    if not value.startswith("https://"):
                        review.add(entry["id"], "unsafe-local-source", scope, "requirements use local or insecure --find-links", "rejected")
            nested = _requirements_include(parts)
            if nested is not None:
                candidate = PurePosixPath(destination).parent / nested
                normalized = posixpath.normpath(candidate.as_posix())
                if candidate.is_absolute() or normalized == ".." or normalized.startswith("../"):
                    review.add(entry["id"], "unsafe-include", scope, "requirements include is not a portable contribution path", "rejected")
                else:
                    _scan_requirements(review, entry, directory, inputs, relative_path(normalized), seen)
            else:
                _scan_values(review, entry["id"], line, scope)
                if line.startswith("-"):
                    option = parts[0].split("=", 1)[0] if parts else ""
                    if option not in {"--index-url", "--extra-index-url", "--find-links", "--no-index", "--prefer-binary", "--only-binary", "--no-binary", "--require-hashes", "--pre", "--trusted-host", "-e", "--editable"}:
                        review.add(entry["id"], "installer-option", scope, "installer options outside the reviewed standard set need inspection")
                elif not _URL.search(line):
                    first = parts[0] if parts else ""
                    if first.endswith((".whl", ".tar.gz", ".zip", ".tgz")) or "/" in first or "\\" in first:
                        review.add(entry["id"], "unsafe-local-source", scope, "local package or archive requirement is not a portable locked source", "rejected")
                    else:
                        try:
                            parse_package_requirement(line.split(" --", 1)[0])
                        except NodePhellError:
                            review.add(entry["id"], "invalid-input", scope, "unsupported requirement cannot be source-reviewed", "rejected")
    except (ValueError, UnicodeError, NodePhellError):
        review.add(entry["id"], "invalid-input", scope, "requirements input cannot be inspected safely", "rejected")


def markdown_report(report: dict) -> str:
    lines = ["# Dependency source review", "", "Human review is required before every merge.", "", "```json", json.dumps(report["counts"], indent=2), "```", ""]
    if report.get("report-type") == "contributor-inventory":
        lines[2:2] = [
            "Prepared offline from the exported files. Origins and advisories were not checked online; no maintainer approvals were consulted.", "",
            "This inventory is contributor-supplied evidence, not approval to publish. Maintainers regenerate their own audit with a trusted policy.", "",
            "## Configuration", "", "```json", json.dumps(report["configuration"], indent=2, ensure_ascii=True), "```", "",
            "## Exported files", "", "```json", json.dumps(report["files"], indent=2, ensure_ascii=True), "```", "",
            "The JSON report records all source findings. Items below still need verification or inspection.", "",
        ]
    for item in report["findings"]:
        if item["status"] in {"verified-pypi", "approved"}:
            continue
        lines.extend((
            f"## {item['status']}: {item['kind']}", "", item["reason"], "",
            "```json", json.dumps({key: item[key] for key in ("id", "facts", "configurations")}, indent=2, ensure_ascii=True), "```", "",
        ))
    return "\n".join(lines)
