import hashlib
import io
import json
from pathlib import Path
import tempfile
import unittest
from urllib.error import HTTPError
import warnings
import zipfile

from updater import RELEASE_FILES, check_for_update, select_runtime


class UpdaterTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.install = self.root / 'install'
        self.cache = self.root / 'cache'
        self.install.mkdir()
        self.user = self.root / 'user.json'
        self.user.write_text('private', encoding='utf-8')
        for name in RELEASE_FILES:
            (self.install / name).write_text('old', encoding='utf-8')
        (self.install / 'VERSION').write_text('1.1.0', encoding='utf-8')
        (self.install / 'update_config.json').write_text(
            json.dumps({'repository': 'owner/repo'}), encoding='utf-8')

    def archive(self, *, extra=None, omit=None, repository='owner/repo', version='1.2.0'):
        output = io.BytesIO()
        with zipfile.ZipFile(output, 'w') as archive:
            for name in RELEASE_FILES:
                if name == omit:
                    continue
                data = 'new'
                if name == 'VERSION':
                    data = version
                if name == 'update_config.json':
                    data = json.dumps({'repository': repository})
                archive.writestr(name, data)
            if extra:
                archive.writestr(extra, 'unexpected')
        return output.getvalue()

    def fetcher(self, data, *, digest=None, tag='v1.2.0', asset_changes=None, release_changes=None):
        version = tag.removeprefix('v')
        asset = {
            'name': f'FuxiangMindMap-{version}.zip',
            'state': 'uploaded',
            'size': len(data),
            'digest': digest or 'sha256:' + hashlib.sha256(data).hexdigest(),
            'browser_download_url': f'https://github.com/owner/repo/releases/download/{tag}/FuxiangMindMap-{version}.zip',
        }
        original_url = asset['browser_download_url']
        asset.update(asset_changes or {})
        def fetch(url, limit):
            if url == 'https://api.github.com/repos/owner/repo/releases/latest':
                release = {'tag_name': tag, 'assets': [asset], 'draft': False, 'prerelease': False}
                release.update(release_changes or {})
                return json.dumps(release).encode()
            if url == original_url:
                return data
            raise AssertionError(url)
        return fetch

    def limited_fetcher(self, data, *, status=403, manifest_changes=None, **options):
        normal = self.fetcher(data, **options)
        api = 'https://api.github.com/repos/owner/repo/releases/latest'
        manifest = 'https://github.com/owner/repo/releases/latest/download/FuxiangMindMap-update.json'
        calls = []

        def fetch(url, limit):
            calls.append(url)
            if url == api:
                raise HTTPError(url, status, 'simulated', {}, None)
            if url == manifest:
                if status not in (403, 429):
                    self.fail('Unexpected fallback')
                release = json.loads(normal(api, limit))
                release['repository'] = 'owner/repo'
                release.update(manifest_changes or {})
                return json.dumps(release).encode()
            return normal(url, limit)

        return fetch, calls

    def test_rate_limit_uses_validated_manifest(self):
        for status in (403, 429):
            with self.subTest(status=status):
                fetch, calls = self.limited_fetcher(self.archive(), status=status)
                cache = self.cache / str(status)
                self.assertEqual(check_for_update(self.install, cache, fetch=fetch), '1.2.0')
                self.assertNotEqual(select_runtime(self.install, cache), self.install)
                self.assertEqual(calls[:2], [
                    'https://api.github.com/repos/owner/repo/releases/latest',
                    'https://github.com/owner/repo/releases/latest/download/FuxiangMindMap-update.json',
                ])
                self.assertEqual(len(calls), 3)
                self.assertEqual(self.user.read_text(encoding='utf-8'), 'private')

    def test_manifest_rejects_wrong_repository_and_invalid_assets(self):
        cases = [
            {'manifest_changes': {'repository': 'other/repo'}},
            {'manifest_changes': {'repository': None}},
            {'manifest_changes': {'draft': True}},
            {'manifest_changes': {'prerelease': True}},
            {'asset_changes': {'digest': 'sha256:invalid'}},
            {'asset_changes': {'digest': 'sha256:' + '0' * 64}},
            {'asset_changes': {'size': 1}},
            {'asset_changes': {'browser_download_url': 'https://example.com/file.zip'}},
            {'archive': self.archive(repository='other/repo')},
        ]
        for case in cases:
            with self.subTest(case=case.keys()):
                options = dict(case)
                data = options.pop('archive', self.archive())
                fetch, calls = self.limited_fetcher(data, **options)
                with self.assertRaises((ValueError, OSError)):
                    check_for_update(self.install, self.cache, fetch=fetch)
                self.assertGreaterEqual(len(calls), 2)
                self.assertEqual(select_runtime(self.install, self.cache), self.install)
                self.assertEqual(self.user.read_text(encoding='utf-8'), 'private')

    def test_other_http_errors_do_not_fallback(self):
        for status in (404, 500):
            with self.subTest(status=status):
                fetch, calls = self.limited_fetcher(self.archive(), status=status)
                with self.assertRaises(HTTPError):
                    check_for_update(self.install, self.cache, fetch=fetch)
                self.assertEqual(calls, ['https://api.github.com/repos/owner/repo/releases/latest'])

    def test_unconfigured_does_not_fetch(self):
        (self.install / 'update_config.json').write_text('{}', encoding='utf-8')
        def fail(*args):
            self.fail('Unexpected network request')
        self.assertIsNone(check_for_update(self.install, self.cache, fetch=fail))

    def test_version_comparison(self):
        (self.install / 'VERSION').write_text('1.10.0', encoding='utf-8')
        self.assertIsNone(check_for_update(self.install, self.cache, fetch=self.fetcher(self.archive())))

    def test_stage_and_fallback(self):
        data = self.archive()
        self.assertEqual(check_for_update(self.install, self.cache, fetch=self.fetcher(data)), '1.2.0')
        runtime = select_runtime(self.install, self.cache)
        self.assertNotEqual(runtime, self.install)
        self.assertEqual((runtime / 'VERSION').read_text(encoding='utf-8').strip(), '1.2.0')
        (runtime / 'app.js').write_text('corrupt', encoding='utf-8')
        self.assertEqual(select_runtime(self.install, self.cache), self.install)
        self.assertEqual((self.install / 'app.js').read_text(encoding='utf-8'), 'old')
        self.assertEqual(self.user.read_text(encoding='utf-8'), 'private')

    def test_reject_invalid_assets(self):
        cases = [
            (self.archive(), 'sha256:' + '0' * 64),
            (self.archive(extra='extra.txt'), None),
            (self.archive(extra='../escape'), None),
            (self.archive(repository='other/repo'), None),
            (self.archive(omit='app.js'), None),
        ]
        for data, digest in cases:
            with self.subTest(digest=digest, size=len(data)):
                with self.assertRaises((ValueError, OSError)):
                    check_for_update(self.install, self.cache, fetch=self.fetcher(data, digest=digest))
                self.assertEqual(select_runtime(self.install, self.cache), self.install)
                self.assertEqual(self.user.read_text(encoding='utf-8'), 'private')
                self.assertEqual((self.install / 'app.js').read_text(encoding='utf-8'), 'old')

    def test_draft_and_prerelease_are_ignored(self):
        for flag in ('draft', 'prerelease'):
            with self.subTest(flag=flag):
                fetch = self.fetcher(self.archive(), release_changes={flag: True})
                def metadata_only(url, limit):
                    self.assertIn('api.github.com', url)
                    return fetch(url, limit)
                self.assertIsNone(check_for_update(self.install, self.cache, fetch=metadata_only))

    def test_invalid_asset_metadata(self):
        changes = [
            {'browser_download_url': 'https://example.com/file.zip'},
            {'digest': None}, {'digest': 'sha256:invalid'},
            {'digest': 'sha256:' + '0' * 64},
            {'size': 1}, {'size': -1}, {'size': True}, {'state': 'open'},
        ]
        for change in changes:
            with self.subTest(change=change):
                with self.assertRaises((ValueError, OSError)):
                    check_for_update(self.install, self.cache,
                                     fetch=self.fetcher(self.archive(), asset_changes=change))
                self.assertEqual(select_runtime(self.install, self.cache), self.install)

    def test_bad_zip_duplicate_and_version(self):
        output = io.BytesIO(self.archive())
        with warnings.catch_warnings():
            warnings.simplefilter('ignore', UserWarning)
            with zipfile.ZipFile(output, 'a') as archive:
                archive.writestr('app.js', 'duplicate')
        for data in (b'not a zip', output.getvalue(), self.archive(version='1.3.0')):
            with self.subTest(size=len(data)):
                with self.assertRaises((ValueError, OSError)):
                    check_for_update(self.install, self.cache, fetch=self.fetcher(data))
                self.assertEqual(select_runtime(self.install, self.cache), self.install)

    def test_previous_version_and_interrupted_staging(self):
        check_for_update(self.install, self.cache, fetch=self.fetcher(self.archive()))
        previous = select_runtime(self.install, self.cache)
        check_for_update(self.install, self.cache, fetch=self.fetcher(
            self.archive(version='1.3.0'), tag='v1.3.0'))
        latest = select_runtime(self.install, self.cache)
        self.assertNotEqual(previous, latest)
        (latest / 'app.js').write_text('broken', encoding='utf-8')
        (latest.parent / '.pending-interrupted').mkdir()
        self.assertEqual(select_runtime(self.install, self.cache), previous)

    def test_repository_isolation(self):
        check_for_update(self.install, self.cache, fetch=self.fetcher(self.archive()))
        other = self.root / 'other-install'
        other.mkdir()
        (other / 'VERSION').write_text('1.1.0', encoding='utf-8')
        (other / 'update_config.json').write_text(
            json.dumps({'repository': 'other/repo'}), encoding='utf-8')
        self.assertEqual(select_runtime(other, self.cache), other)


if __name__ == '__main__':
    unittest.main()
