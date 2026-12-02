# SPDX-License-Identifier: GPL-3.0-only

from pathlib import Path
import hashlib
import json
import tempfile
import time
import unittest
from unittest.mock import Mock, patch

from nodephell.catalogue_cli import catalogue_command
from nodephell.errors import NodePhellError
from nodephell.source_review import (
    PyPIRecords, SourceReview, _PyPIRedirects, audit_sources, load_policy, markdown_report,
)


URL = "https://files.pythonhosted.org/packages/ab/demo-1.0-py3-none-any.whl"
SHA = "a" * 64


def policy(path, approvals=()):
    text = 'schema-version = 1\nverify-pypi = true\nreview-source-builds = true\n'
    for identifier in approvals:
        text += f'\n[[approvals]]\nid = "{identifier}"\nreason = "Inspected this exact source"\n'
    path.write_text(text)


def collection(root, *, url=URL, digest=SHA, vcs=None, extra=None):
    directory = root / 'projects/demo/1.0/linux-x86_64'
    directory.mkdir(parents=True)
    (directory / 'README.md').write_text('Test\n')
    (directory / 'configuration.toml').write_text('schema-version = 1\nupstream = "https://example.invalid/team/demo"\ntested-commits = ["' + 'b' * 40 + '"]\n')
    text = 'lock-version = "1.0"\ncreated-by = "nodephell"\n[[packages]]\nname = "demo"\nversion = "1.0"\n'
    if vcs is None:
        text += f'[[packages.wheels]]\nname = "demo-1.0-py3-none-any.whl"\nurl = {json.dumps(url)}\nhashes = {{sha256 = "{digest}"}}\n'
    else:
        text += '[packages.vcs]\ntype = "git"\n' + '\n'.join(f'{key} = {json.dumps(value)}' for key, value in vcs.items()) + '\n'
    (directory / 'nodephell.lock.toml').write_text(text)
    for name, contents in (extra or {}).items():
        (directory / name).write_text(contents)
    policy(root / 'source-policy.toml')
    return directory


def records(*, url=URL, digest=SHA, yanked=False, advisories=()):
    value = Mock()
    value.release.return_value = {
        'files': [{'filename': 'demo-1.0-py3-none-any.whl', 'url': url, 'sha256': digest, 'yanked': yanked}],
        'advisories': list(advisories),
    }
    return value


class SourceReviewTests(unittest.TestCase):
    def test_redacted_duplicate_cannot_hide_rejection(self):
        review = SourceReview({"approvals": {}}, records())
        facts = {"url": "https://pypi.org/simple"}
        review.add("one", "source-reference", facts, "safe", "verified-pypi")
        review.add("two", "source-reference", facts, "credentials", "rejected")
        review.add("three", "source-reference", facts, "safe", "verified-pypi")
        report = review.document()
        self.assertFalse(report["passed"])
        self.assertEqual(report["findings"][0]["status"], "rejected")
        self.assertEqual(report["findings"][0]["configurations"], ["one", "three", "two"])

    def test_pypi_requires_exact_release_record_and_never_fetches_package_bytes(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            collection(root)
            provider = records()
            report = audit_sources(root, records=provider)
            self.assertTrue(report['passed'])
            self.assertTrue(report['human-merge-review-required'])
            self.assertEqual(report['counts'], {'verified-pypi': 1})
            provider.release.assert_called_once_with('demo', '1.0')

    def test_pypi_hash_url_and_filename_mismatches_are_rejected(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            collection(root)
            for provider in (records(digest='c' * 64), records(url=URL + 'other')):
                report = audit_sources(root, records=provider)
                self.assertFalse(report['passed'])
                self.assertEqual(report['counts'], {'rejected': 1})

    def test_unavailable_pypi_proof_is_pending_not_trusted_by_hostname(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            collection(root)
            provider = records()
            provider.release.side_effect = NodePhellError('offline')
            report = audit_sources(root, records=provider)
            self.assertEqual(report['counts'], {'verification-pending': 1})
            self.assertFalse(report['passed'])

    def test_external_approval_is_exact_and_a_contribution_cannot_self_approve(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            directory = collection(root / 'contribution', url='https://provider.invalid/demo-1.0-py3-none-any.whl')
            trusted = root / 'trusted-policy.toml'
            policy(trusted)
            report = audit_sources(root / 'contribution', policy_path=trusted, records=records())
            identifier = report['findings'][0]['id']
            policy(root / 'contribution/source-policy.toml', [identifier])
            self.assertFalse(audit_sources(root / 'contribution', policy_path=trusted, records=records())['passed'])
            policy(trusted, [identifier])
            self.assertTrue(audit_sources(root / 'contribution', policy_path=trusted, records=records())['passed'])
            lock = directory / 'nodephell.lock.toml'
            lock.write_text(lock.read_text().replace(SHA, 'c' * 64))
            self.assertFalse(audit_sources(root / 'contribution', policy_path=trusted, records=records())['passed'])

    def test_git_approval_binds_commit_and_subdirectory_and_reviews_build_code(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            directory = collection(root, vcs={'url': 'https://github.com/example/demo.git', 'commit-id': 'b' * 40, 'subdirectory': 'packages/demo'})
            provider = records()
            report = audit_sources(root, records=provider)
            self.assertEqual({item['kind'] for item in report['findings']}, {'package', 'source-build'})
            self.assertFalse(report['passed'])
            provider.release.assert_not_called()
            policy(root / 'source-policy.toml', [item['id'] for item in report['findings']])
            self.assertTrue(audit_sources(root, records=provider)['passed'])
            path = directory / 'nodephell.lock.toml'
            path.write_text(path.read_text().replace('packages/demo', 'packages/other'))
            self.assertFalse(audit_sources(root, records=provider)['passed'])

    def test_runtime_and_support_files_are_included_in_review(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            directory = collection(root, extra={'launcher.sh': '#!/bin/sh\necho hello\n'})
            descriptor = directory / 'configuration.toml'
            descriptor.write_text(descriptor.read_text() + '\n[files]\n"nodephell.lock.toml" = "nodephell.lock.toml"\n"launcher.sh" = "launcher.sh"\n')
            path = directory / 'nodephell.lock.toml'
            path.write_text(path.read_text() + '\n[tool.nodephell.runtime]\nimplementation = "cpython"\nversion = "3.12.15"\nplatform = "x86_64-unknown-linux-gnu"\nname = "python.tar.gz"\nurl = "https://provider.invalid/python.tar.gz"\n[tool.nodephell.runtime.hashes]\nsha256 = "' + SHA + '"\n')
            report = audit_sources(root, records=records())
            self.assertEqual({item['kind'] for item in report['findings'] if item['status'] == 'needs-review'}, {'runtime', 'support-file'})

    def test_credentials_private_hosts_and_insecure_urls_are_rejected_and_redacted(self):
        for url in ('https://person:secret@provider.invalid/demo.whl?token=secret', 'http://provider.invalid/demo.whl', 'https://127.0.0.1/demo.whl'):
            with self.subTest(url=url), tempfile.TemporaryDirectory() as temporary:
                root = Path(temporary)
                directory = collection(root, extra={'requirements-extra.txt': 'demo @ ' + url + '\n'})
                report = audit_sources(root, records=records())
                self.assertIn('rejected', report['counts'])
                self.assertNotIn('secret', json.dumps(report))
                self.assertNotIn('person:', markdown_report(report))

    def test_custom_requirements_includes_indexes_and_tls_bypass_are_inspected(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            directory = collection(root, extra={'profile.txt': '-r missing-upstream.txt\n--extra-index-url https://provider.invalid/simple\n--trusted-host provider.invalid\n'})
            path = directory / 'nodephell.lock.toml'
            path.write_text(path.read_text() + '\n[tool.nodephell.source]\nfingerprint = "' + SHA + '"\nrequirements = ["profile.txt"]\n')
            descriptor = directory / 'configuration.toml'
            descriptor.write_text(descriptor.read_text() + '\n[files]\n"profile.txt" = "profile.txt"\n"nodephell.lock.toml" = "nodephell.lock.toml"\n')
            report = audit_sources(root, records=records())
            kinds = {item['kind'] for item in report['findings']}
            self.assertTrue({'upstream-input', 'source-reference', 'unsafe-installer-option'}.issubset(kinds))
            self.assertFalse(report['passed'])

    def test_missing_artifact_does_not_silently_pass(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            directory = collection(root)
            path = directory / 'nodephell.lock.toml'
            path.write_text(path.read_text().partition('[[packages.wheels]]')[0])
            report = audit_sources(root, records=records())
            self.assertEqual(report['counts'], {'rejected': 1})

    def test_yanked_files_and_advisories_need_additional_review(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            collection(root)
            report = audit_sources(root, records=records(yanked=True, advisories=['PYSEC-EXAMPLE']))
            self.assertFalse(report['passed'])
            self.assertEqual({item['kind'] for item in report['findings']}, {'package', 'advisories', 'yanked-artifact'})

    def test_offline_cache_and_metadata_request_budget_fail_closed(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            cache = root / 'cache'
            client = PyPIRecords(cache)
            receipt = {'name': 'demo', 'version': '1.0', 'checked-at': time.time(), 'files': [], 'advisories': []}
            with patch.object(client, 'fetch', return_value=receipt) as fetch:
                client.release('demo', '1.0')
                client.release('demo', '1.0')
                fetch.assert_called_once()
            offline = PyPIRecords(cache, offline=True)
            with patch.object(offline, 'fetch', side_effect=AssertionError('network')):
                self.assertEqual(offline.release('demo', '1.0'), receipt)
                with self.assertRaises(NodePhellError):
                    offline.release('other', '2.0')
            client.requests = 250
            with self.assertRaisesRegex(NodePhellError, 'budget'):
                client.fetch('demo', '1.0')

    def test_pypi_redirects_cannot_fetch_an_untrusted_server(self):
        with self.assertRaises(NodePhellError):
            _PyPIRedirects().redirect_request(None, None, 302, '', {}, 'https://other.invalid/metadata')

    def test_metadata_fetch_uses_fixed_origin_and_validates_release_identity(self):
        with tempfile.TemporaryDirectory() as temporary:
            client = PyPIRecords(Path(temporary))
            response = Mock()
            response.__enter__ = Mock(return_value=response)
            response.__exit__ = Mock(return_value=False)
            data = {'info': {'name': 'demo', 'version': '1.0'}, 'urls': [
                {'filename': 'demo.whl', 'url': URL, 'digests': {'sha256': SHA}},
            ], 'vulnerabilities': [{'id': 'PYSEC-EXAMPLE'}]}
            response.read.return_value = json.dumps(data).encode()
            with patch('nodephell.source_review.build_opener') as opener:
                opener.return_value.open.return_value = response
                receipt = client.fetch('demo', '1.0')
                request = opener.return_value.open.call_args.args[0]
                self.assertEqual(request.full_url, 'https://pypi.org/pypi/demo/1.0/json')
                self.assertEqual(receipt['files'][0]['sha256'], SHA)
                self.assertEqual(receipt['advisories'], ['PYSEC-EXAMPLE'])
                data['info']['name'] = 'different'
                response.read.return_value = json.dumps(data).encode()
                with self.assertRaises(NodePhellError):
                    client.fetch('demo', '1.0')

    def test_policy_rejects_blanket_host_trust_and_duplicate_approvals(self):
        with tempfile.TemporaryDirectory() as temporary:
            path = Path(temporary) / 'policy.toml'
            policy(path)
            with path.open('a') as handle:
                handle.write('trusted-hosts = ["github.com"]\n')
            with self.assertRaises(NodePhellError):
                load_policy(path)
            policy(path, [SHA, SHA])
            with self.assertRaises(NodePhellError):
                load_policy(path)

    def test_cli_writes_review_queue_and_exits_nonzero_for_unapproved_sources(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            collection(root / 'collection', url='https://provider.invalid/demo-1.0-py3-none-any.whl')
            with patch('builtins.print'):
                status = catalogue_command(['audit', str(root / 'collection'), '--offline', '--report', str(root / 'review.json'), '--markdown', str(root / 'review.md')])
            self.assertEqual(status, 2)
            report = json.loads((root / 'review.json').read_text())
            self.assertIn(report['findings'][0]['id'], (root / 'review.md').read_text())
            self.assertTrue(report['human-merge-review-required'])
