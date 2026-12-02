<!-- SPDX-License-Identifier: GPL-3.0-only -->

# Reviewing sources before sharing a configuration

A working lockfile is useful, but running successfully does not make its
dependencies safe to distribute. The shared collection requires human review
before every merge. NodePhell can prepare a source report to help with that
review, without installing the submitted dependencies or running their code.

This is a publication check. It does not restrict which sources a private
project can use, change normal installation, or automatically approve a pull
request. Automated submission is not implemented yet.

## Generate the report

`catalogue export` automatically prepares an offline contributor inventory in
`contribution-review.json` and `contribution-review.md`. It includes project
metadata, file hashes, and declared dependency sources for that export. It
performs no online verification, consults no approvals or cache, and does not
investigate upstream dependency compatibility. PyPI-hosted artifacts await
verification. Keep the reports with the contribution; they are not imported
as project dependencies and are not authoritative evidence of approval.

The maintainer audit below is a separate, independently regenerated check.

After exporting a configuration into a collection checkout, run:

```sh
nodephell catalogue check /path/to/NodePhell-Lockfiles
nodephell catalogue audit /path/to/NodePhell-Lockfiles \
  --policy /path/to/trusted/source-policy.toml \
  --report /tmp/source-review.json \
  --markdown /tmp/source-review.md
```

The policy defaults to `source-policy.toml` in the collection. A maintainer
reviewing a contribution should explicitly select a trusted copy, rather than
use approvals supplied by that contribution. Export itself does not make
network requests to audit sources; this is a separate command.

`check` validates collection structure and index freshness. `audit` inspects
origins in locks, dependency declarations, requirements includes, interpreter
and host downloads, and supplied support files. Use both. Neither command
proves that every declared dependency is necessary.

The audit may retrieve release metadata from the fixed PyPI JSON API. It does
not download artifacts, clone Git repositories, run builds, or execute supplied
launchers. HTTPS redirects for these metadata requests must remain on PyPI.
Untrusted artifact URLs are recorded for inspection without being contacted;
their redirect chains are not probed.

## Read the results

| Result | Meaning |
| --- | --- |
| `verified-pypi` | Package name, version, filename, URL, and SHA-256 match the official PyPI release record, or the declaration names the official PyPI index. |
| `needs-review` | An exact external source, source build, support file, retained upstream input, or other declaration needs maintainer inspection. |
| `approved` | The trusted policy contains an approval for this exact finding. |
| `verification-pending` | PyPI metadata is unavailable, invalid, or absent from the fresh offline cache. Retry verification; this is not an approval. |
| `rejected` | An invalid or insecure source, unsupported identity, TLS bypass, or inconsistent PyPI artifact must be corrected. |

The command exits with status **2** if any findings remain unresolved and **0**
otherwise. A zero result still requires human review before merging. Finding
IDs and affected configurations are included in the JSON report; Markdown
lists the outstanding review queue.

PyPI origin verification is not a malware verdict. A package installed through
pip can come from an arbitrary index or Git server. Conversely, a PyPI package
can contain harmful code. Review the diff, names, necessity, maintainers, and
requested sources; do not install an unreviewed contribution just to check it.
Yanked artifacts and vulnerability advisories returned by PyPI receive
additional findings. PyPI source archives also require source-build review,
since builds can execute code and obtain further build dependencies.

## Record an exact approval

The collection starts with this maintainer-controlled policy:

```toml
schema-version = 1
verify-pypi = true
review-source-builds = true
```

After inspection, add the finding ID from the report and explain the decision:

```toml
[[approvals]]
id = "<64-character review ID>"
subject = "Readable description of this exact source"
reason = "What was inspected and why this source was accepted"
```

Artifact IDs bind the package, version, URL, filename, and hash. Git IDs bind
the repository, full commit, and subdirectory. Changed artifacts and commits
need new approvals. Source-build findings are separate. Support-file and
declaration findings bind their file content hashes; shared exact sources can
reuse a decision across configurations. There is no blanket GitHub or
alternate-index allowlist. Rejected and verification-pending findings cannot
be bypassed with an approval.

Missing upstream requirements files are identified by the upstream repository,
recorded revisions, and path. Inspect those files at the recorded revision;
the audit cannot prove the content or safety of inputs absent from the export.
It also does not resolve dependencies or audit future resolutions. Preserve the
exact lock, review all supplied code, and check retained upstream inputs.

URLs containing credentials, query strings, or unsupported fragments are
rejected conservatively. Public reports remove credentials, queries, and local
source paths. Prefer portable, credential-free source declarations. This
initial policy format intentionally supports exact approvals rather than
project-specific rules.

## Cache and network limits

Verified release metadata is cached for 24 hours outside the collection, with
one lookup per package/version per audit. `--cache-dir PATH` chooses its
location. `--offline` uses only fresh receipts and reports missing evidence as
pending; it never silently trusts a hostname. Metadata requests are limited to
250 requests and 16 MiB per run, with a 4 MiB limit per response and a 20-second
request timeout. Limit failures leave verification pending. No dependency
downloads are needed to generate this report.

The API used is documented in [PyPI's JSON API reference](https://docs.pypi.org/api/json/).

## Collection CI and human review

The collection workflow uses read-only permissions and ordinary pull-request
events. It checks out the pull request's **base revision** for the trusted
policy, so a contribution cannot approve itself by adding approval IDs. Accept
policy decisions through a separate reviewed change to the base branch, then
update the contribution against that base and rerun its checks. On a push to
the main branch, the accepted policy is used.

The review queue appears in the Actions job summary. No contributed code or
dependencies are executed by these checks. The initial policy approves no
external sources, including those in existing configurations: those findings
remain queued until inspected.

`CODEOWNERS` identifies the maintainer, but does not enforce merge restrictions
by itself. Repository rules must require owner review, successful checks, and
approval of the latest changes, with bypasses restricted. Protect the workflow,
policy, and owner file as well as contributions. See GitHub's
[code-owner documentation](https://docs.github.com/en/repositories/managing-your-repositorys-settings-and-features/customizing-your-repository/about-code-owners).

## Live source audit — 2026-12-02

Confirmed the metadata-only audit against all three shared configurations:

```sh
nodephell catalogue audit /path/to/NodePhell-Lockfiles \
  --report /tmp/source-review.json --markdown /tmp/source-review.md
```

The run reported **127 verified-pypi** and **27 needs-review** findings, with
no verification-pending or rejected findings. The review queue contained:

| Kind | Findings |
| --- | ---: |
| External package artifacts | 14 |
| Interpreter artifacts | 2 |
| External index/direct-reference declarations | 3 |
| Supplied support files | 2 |
| Retained upstream requirements input | 1 |
| Package release advisory reports | 5 |

PyPI reported advisories for Pillow 12.3.0, Starlette 0.52.1, Transformers
4.57.6, Gradio 6.2.0, and setuptools 81.0.0. These are release-metadata
findings, not completed assessments of applicability or exploitability; some
advisory identifiers may refer to the same underlying issue. No approvals or
package updates were made. The audit checks origins without downloading or
executing contributed dependencies. Source approvals remain outstanding;
the hosted validation is recorded below.


Static inspection subsequently grouped the five package findings into 62
distinct advisory identities and identified upstream constraints blocking the
reported fixes. See the [ACE-Step review](https://github.com/JustTryingToGetSomeWorkDone/NodePhell-Lockfiles/blob/main/docs/reviews/ace-step-advisories-2026-12-02.md)
for conditions, unresolved paths, and a metadata-only upgrade candidate. No
approvals or dependency changes were made.

## Hosted workflow validation — 2026-12-02

Confirmed the [follow-up hosted run](https://github.com/JustTryingToGetSomeWorkDone/NodePhell-Lockfiles/actions/runs/46810777689)
on collection commit `b794bf9`. All three checkouts and catalogue validation
passed. The check annotation reports 127 verified PyPI artifacts and 27 items
needing review. The audit exited 2, so the overall job remains red until the
review queue is addressed; this does not indicate an application failure.
The report summary was published, and the updated reporting step fails if its
JSON or Markdown report is missing. Both report-present and report-missing
cases passed a local shell smoke check before publication.

This exercised the push workflow. A live PR attempt to self-approve has not
been performed. Trusted-policy selection has unit coverage; the workflow uses
the PR base revision. Merge protections are still not enabled: applying them
requires authenticated GitHub settings access. The [settings checklist](https://github.com/JustTryingToGetSomeWorkDone/NodePhell-Lockfiles/blob/main/docs/source-review.md#merge-rule-settings)
records the intended rule. No approvals, package changes, or release tags were
introduced during this validation.
