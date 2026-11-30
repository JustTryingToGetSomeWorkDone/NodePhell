# SPDX-License-Identifier: GPL-3.0-only

"""Git source validation and immutable source identities."""

from __future__ import annotations

from dataclasses import dataclass
import hashlib
import json
import re
from urllib.parse import parse_qs, quote, unquote, urlsplit, urlunsplit

from .errors import NodePhellError


def _text(value: object) -> bool:
    return isinstance(value, str) and bool(value) and not any(
        character.isspace() or ord(character) < 32 or ord(character) == 127
        for character in value
    )


def validate_repository(url: str) -> None:
    try:
        parsed = urlsplit(url)
        valid = (
            _text(url)
            and parsed.scheme in {"https", "ssh"}
            and parsed.hostname
            and parsed.port != 0
            and parsed.path not in {"", "/"}
            and not parsed.query
            and not parsed.fragment
            and parsed.password is None
            and (parsed.scheme == "ssh" or parsed.username is None)
            and "@" not in unquote(parsed.path)
            and "\\" not in unquote(url)
            and _text(unquote(url))
        )
    except (ValueError, TypeError, AttributeError):
        valid = False
    if not valid:
        raise NodePhellError(
            "Git sources require an HTTPS or SSH repository URL without "
            "embedded passwords, HTTPS credentials, query strings, or fragments"
        )


def validate_subdirectory(value: str | None) -> None:
    if value is None:
        return
    if (
        not _text(value)
        or "\\" in value
        or ":" in value
        or any(part in {"", ".", ".."} for part in value.split("/"))
    ):
        raise NodePhellError(
            "Git subdirectory must be a relative path inside the repository"
        )


def validate_revision(value: str | None) -> None:
    if value is not None and (not _text(value) or value.startswith("-")):
        raise NodePhellError("invalid requested Git revision")


def parse_git_requirement(url: str) -> tuple[str, str | None, str | None]:
    """Split pip's git+ URL into repository, requested ref, and subdirectory."""
    if not isinstance(url, str) or not url.startswith("git+"):
        raise NodePhellError("expected a git+https or git+ssh dependency URL")
    try:
        parsed = urlsplit(url[4:])
        path, separator, revision = parsed.path.rpartition("@")
        repository = urlunsplit((
            parsed.scheme, parsed.netloc,
            path if separator else parsed.path, parsed.query, "",
        ))
        requested = unquote(revision) if separator else None
        fragments = parse_qs(
            parsed.fragment, keep_blank_values=True, strict_parsing=True,
        )
        if set(fragments) - {"subdirectory"} or any(
            len(values) != 1 for values in fragments.values()
        ):
            raise ValueError("unsupported Git URL fragment")
        subdirectory = fragments.get("subdirectory", [None])[0]
    except (ValueError, TypeError) as error:
        raise NodePhellError("invalid Git dependency URL or fragment") from error
    validate_repository(repository)
    validate_revision(requested)
    validate_subdirectory(subdirectory)
    return repository, requested, subdirectory


@dataclass(frozen=True)
class GitArtifact:
    url: str
    commit_id: str
    requested_revision: str | None = None
    subdirectory: str | None = None

    def __post_init__(self) -> None:
        validate_repository(self.url)
        if not isinstance(self.commit_id, str) or re.fullmatch(
            r"(?:[0-9a-f]{40}|[0-9a-f]{64})", self.commit_id
        ) is None:
            raise NodePhellError("Git source requires a full hexadecimal commit ID")
        validate_revision(self.requested_revision)
        validate_subdirectory(self.subdirectory)

    @property
    def kind(self) -> str:
        return "git"

    @property
    def name(self) -> str:
        return "git"

    @property
    def hashes(self) -> tuple[tuple[str, str], ...]:
        # A Git source identity is not an archive checksum for pip --require-hashes.
        return ()

    @property
    def sha256(self) -> str:
        """Store key for repo + immutable commit + project root, not file bytes."""
        identity = json.dumps([self.url, self.commit_id, self.subdirectory])
        return hashlib.sha256(identity.encode("utf-8")).hexdigest()

    @property
    def requirement_url(self) -> str:
        result = f"git+{self.url}@{self.commit_id}"
        if self.subdirectory is not None:
            result += "#subdirectory=" + quote(self.subdirectory, safe="/")
        return result

    @classmethod
    def from_report(cls, download: dict) -> GitArtifact:
        info = download.get("vcs_info")
        if not isinstance(info, dict) or info.get("vcs") != "git":
            raise NodePhellError("only Git VCS dependencies are supported")
        return cls(
            download.get("url"), info.get("commit_id"),
            info.get("requested_revision"), download.get("subdirectory"),
        )
