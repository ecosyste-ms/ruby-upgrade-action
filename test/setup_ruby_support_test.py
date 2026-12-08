import importlib.util
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

MODULE_PATH = Path(__file__).with_name('..').joinpath('setup-ruby-support.py').resolve()
spec = importlib.util.spec_from_file_location('setup_ruby_support', MODULE_PATH)
support = importlib.util.module_from_spec(spec)
spec.loader.exec_module(support)

TARGET = '4.0.7'
OLD_SHA = 'a' * 40
NEW_SHA = 'b' * 40
RELEASE_SHA = 'c' * 40


class SetupRubySupportTest(unittest.TestCase):
    def fetch_fixture(self, url, headers=None):
        if '/tags?' in url:
            return json.dumps([
                {'name': 'v1.1.0', 'commit': {'sha': '1' * 40}},
                {'name': 'v1.2.0', 'commit': {'sha': '2' * 40}},
                {'name': 'v1.3.0', 'commit': {'sha': '3' * 40}},
                {'name': 'v1', 'commit': {'sha': '4' * 40}},
            ])
        versions = {
            'v1.1.0': ['4.0.6'],
            'v1.2.0': ['4.0.6', TARGET],
            'v1.3.0': ['4.0.6', TARGET, '4.0.8'],
        }
        for reference, rubies in versions.items():
            if f'/{reference}/' in url:
                return json.dumps({'ruby': rubies})
        raise AssertionError(f'unexpected URL: {url}')

    def test_earliest_supporting_release(self):
        with patch.object(support, 'fetch_url', side_effect=self.fetch_fixture):
            release, resolved_target = support.earliest_supporting_release(TARGET)
        self.assertEqual(TARGET, resolved_target)
        self.assertEqual('v1.2.0', release['name'])
        self.assertEqual('2' * 40, release['sha'])

    def test_earliest_supporting_release_returns_none_when_newest_release_lacks_target(self):
        def fetch(url, headers=None):
            if '/tags?' in url:
                return json.dumps([{'name': 'v1.1.0', 'commit': {'sha': '1' * 40}}])
            return json.dumps({'ruby': ['4.0.6']})

        with patch.object(support, 'fetch_url', side_effect=fetch):
            self.assertEqual((None, None), support.earliest_supporting_release(TARGET))

    def test_update_workflow_only_replaces_pins_that_do_not_support_target(self):
        original = (
            f"- uses : ruby/setup-ruby@{OLD_SHA} # v1.1.0\n"
            f"- {{ uses: ruby/setup-ruby@{OLD_SHA} }} # v1.1.0\n"
            "- uses: ruby/setup-ruby@v1\n"
            f"- uses: ruby/setup-ruby@{NEW_SHA} # v1.3.0\n"
        )
        release = {'name': 'v1.2.0', 'sha': RELEASE_SHA}

        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / 'ci.yml'
            path.write_text(original, encoding='utf-8')

            def pinned_support(reference, target):
                return reference == NEW_SHA

            with patch.object(support, 'supports_ruby', side_effect=pinned_support):
                self.assertTrue(support.update_workflow(path, TARGET, release))

            self.assertEqual(
                f"- uses : ruby/setup-ruby@{RELEASE_SHA} # v1.2.0\n"
                f"- {{ uses: ruby/setup-ruby@{RELEASE_SHA} }} # v1.2.0\n"
                "- uses: ruby/setup-ruby@v1\n"
                f"- uses: ruby/setup-ruby@{NEW_SHA} # v1.3.0\n",
                path.read_text(encoding='utf-8'),
            )

    def test_resolve_target_expands_short_versions(self):
        versions = ['3.2.9', '3.3.0', '3.3.10', '4.0.7']
        self.assertEqual('3.3.10', support.resolve_target('3.3', versions))
        self.assertEqual('4.0.7', support.resolve_target('4.0.7', versions))
        self.assertIsNone(support.resolve_target('3.4', versions))

    def test_resolve_target_prefers_final_releases_for_short_versions(self):
        versions = ['4.0.0-preview2', '4.0.0-preview3', '4.0.0']
        self.assertEqual('4.0.0', support.resolve_target('4.0', versions))
        self.assertEqual(
            '4.0.0-preview3', support.resolve_target('4.0.0-preview3', versions)
        )
        self.assertIsNone(support.resolve_target('4.0', versions[:2]))

    def test_update_workflow_preserves_hash_versions_in_quoted_flow_values(self):
        original = (
            f'- {{ uses: ruby/setup-ruby@{OLD_SHA} , if: "github.ref == \'refs/tags/#v1.1.0\'" }}\n'
        )
        release = {'name': 'v1.2.0', 'sha': RELEASE_SHA}

        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / 'ci.yml'
            path.write_text(original, encoding='utf-8')
            with patch.object(support, 'supports_ruby', return_value=False):
                self.assertTrue(support.update_workflow(path, TARGET, release))
            self.assertEqual(
                f'- {{ uses: ruby/setup-ruby@{RELEASE_SHA} , if: "github.ref == \'refs/tags/#v1.1.0\'" }}\n',
                path.read_text(encoding='utf-8'),
            )

    def test_update_workflow_does_not_rewrite_hex_prefixed_branch_names(self):
        branch = f"{OLD_SHA}-custom"
        original = f"- uses: ruby/setup-ruby@{branch}" + chr(10)
        release = {'name': 'v1.2.0', 'sha': RELEASE_SHA}

        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / 'ci.yml'
            path.write_text(original, encoding='utf-8')
            with patch.object(support, 'supports_ruby', return_value=False):
                self.assertFalse(support.update_workflow(path, TARGET, release))
            self.assertEqual(original, path.read_text(encoding='utf-8'))

    def test_update_workflow_leaves_supported_file_unchanged(self):
        original = f"- uses: ruby/setup-ruby@{NEW_SHA} # v1.3.0\n"
        release = {'name': 'v1.2.0', 'sha': RELEASE_SHA}

        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / 'ci.yml'
            path.write_text(original, encoding='utf-8')
            with patch.object(support, 'supports_ruby', return_value=True):
                self.assertFalse(support.update_workflow(path, TARGET, release))
            self.assertEqual(original, path.read_text(encoding='utf-8'))


if __name__ == '__main__':
    unittest.main()
