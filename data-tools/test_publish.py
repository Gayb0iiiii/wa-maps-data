"""Offline integration tests of the publication state machine. No real tokens or network."""
import json
import gzip
import base64
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from cryptography.exceptions import InvalidSignature
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

import publish as p

COMMIT = 'a' * 40


def envelope(key, **fields):
    fields.update(schema='wa-regions-v1', valhalla='3.9.3', osm='2026-12-12')
    fields.setdefault('sources', {'test': True})
    signature = base64.b64encode(key.sign(p.protocol.canonical(fields))).decode()
    return json.dumps({'signed': fields, 'signature': signature}).encode()


class FakeGitHub(p.GitHub):
    def __init__(self):
        self.next_write = 0
        self.drafts = {}
        self.assets = {}
        self.downloads = {}
        self.calls = []
        self.last = None
        self.enabled = True
        self.visible = True
        self.protected = True
        self.head = COMMIT
        self.patch_order = []
        self.anon = []
        self.reject = None

    def get(self, url, limit, digest=None, size=None):
        self.anon.append(url)
        data = self.downloads[url]
        if url == self.reject:
            data += b'X'
        p.require(len(data) <= limit and (size is None or len(data) == size)
                  and p.sha(data) == digest, 'public integrity')
        return data

    def call(self, path, method='GET', body=None, upload=None, missing=False):
        self.calls.append((method, path))
        if path == '' and hasattr(self, '_releases'):
            del self._releases
        if not path:
            return dict(full_name=p.REPO, visibility='public', private=not self.visible, archived=False,
                        permissions={'push': True}, default_branch='main')
        if path == '/immutable-releases':
            return {'enabled': self.enabled}
        if path == '/branches/main' or path.startswith('/commits/'):
            return {'protected': self.protected, 'commit': {'sha': self.head}, 'sha': self.head}
        if path == '/releases/latest':
            return self.last
        if path.startswith('/releases?'):
            return list(self.drafts.values())
        if path.startswith('/git/ref/tags/'):
            return None
        if path == '/releases':
            ident = len(self.drafts) + 1
            self.drafts[ident] = dict(body, id=ident)
            self.assets[ident] = {}
            return self.drafts[ident]
        if path.startswith('/releases/'):
            ident = int(path.split('/')[2])
            rel = self.drafts[ident]
            if method == 'PATCH':
                assert rel['draft']
                rel.update(body, immutable=True)
                self.patch_order.append(rel['tag_name'])
                if not rel['prerelease']:
                    assert body['make_latest'] == 'true'
                    self.last = rel
                    self.downloads[p.LATEST] = self.downloads[p.BASE + rel['tag_name'] + '/channel.json']
                return rel
            if method == 'GET' and path == f'/releases/{ident}':
                return rel
            if method == 'GET':
                page = int(path.rsplit('=',1)[1])
                return list(self.assets[ident].values())[(page-1)*100:page*100]
            if method == 'POST':
                name = path.split('=')[1]
                assert name not in self.assets[ident]
                self.downloads[p.BASE + rel['tag_name'] + '/' + name] = upload
                self.assets[ident][name] = dict(name=name, state='uploaded', size=len(upload),
                                               digest='sha256:' + p.sha(upload))
                return self.assets[ident][name]
        raise AssertionError(path)


class PublishTests(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        (self.root / 'objects').mkdir()
        self.key = Ed25519PrivateKey.generate()
        self.github = FakeGitHub()
        self.enterContext(patch.object(p, 'GitHub', return_value=self.github))
        self.enterContext(patch.object(p, 'public_bytes', side_effect=self.github.get))
        self.generation(1)

    def generation(self, n, deletion=False):
        raw = b'public fixture'
        data = gzip.compress(raw, mtime=0)
        name = p.sha(data) + '.gz'
        (self.root / 'objects' / name).write_bytes(data)
        self.url = p.BASE + 'wa-1-1/' + name
        rows = ['features/35-117.jsonl', 'search/35-117.jsonl', 'land/35-117.jsonl',
                'overview/35-117.jsonl', 'atlas/index.json', 'atlas/overview.json',
                'tiles/0/000/001.gph', 'tiles/1/021/011.gph', 'tiles/2/000/123/456.gph']
        if not deletion:
            rows.append('features/34-117.jsonl')
        item = dict(size=len(data), sha256=p.sha(data), url=self.url, raw_sha256=p.sha(raw),
                    raw_size=len(raw), bounds=[117, -36, 118, -35])
        payload = envelope(self.key, sequence=n, commit=COMMIT, files={k: item for k in rows})
        (self.root / 'manifest.json').write_bytes(payload)
        channel = envelope(self.key, sequence=n, manifest_url=p.BASE + f'wa-{n}/manifest.json',
                           manifest_size=len(payload), manifest_sha256=p.sha(payload))
        (self.root / 'channel.json').write_bytes(channel)

    def invoke(self, old=None):
        return p.publish(self.root, old, COMMIT, self.key.public_key().public_bytes_raw())

    def bind_atlas(self, **changes):
        import atlas_archive
        path = self.root/'manifest.json'
        fields = json.loads(path.read_bytes())['signed']
        with TemporaryDirectory(dir=self.root) as tmp:
            out = Path(tmp)/'atlas.zip'
            info = atlas_archive.build(self.root/'objects', fields['files'], out)
            expected = out.read_bytes()
        fields['sources'] = {'tracks': {'archive': {**info, **changes}}}
        signed = envelope(self.key, **fields)
        path.write_bytes(signed)
        pointer = self.root/'channel.json'
        fields = json.loads(pointer.read_bytes())['signed']
        fields.update(manifest_size=len(signed), manifest_sha256=p.sha(signed),
                      sources={'tracks': {'archive': {**info, **changes}}})
        pointer.write_bytes(envelope(self.key, **fields))
        return expected

    def test_signed_atlas_rebuilt_from_reused_objects_and_checked_publicly(self):
        self.invoke()
        self.assertNotIn('atlas.zip', self.github.last['body'])
        self.assertNotIn(p.BASE + 'wa-1-database/atlas.zip', self.github.downloads)
        previous = p.sha(self.github.downloads[p.LATEST])
        self.generation(2, deletion=True)
        expected = self.bind_atlas()
        # The previous generation owns every object. A stray ZIP cannot be trusted.
        (self.root/'atlas.zip').write_bytes(b'untrusted')
        for path in (self.root/'objects').iterdir():
            path.unlink()
        self.invoke(previous)
        link = p.BASE + 'wa-2-database/atlas.zip'
        self.assertEqual(self.github.downloads[link], expected)
        self.assertIn(link, self.github.last['body'])
        self.assertIn(link, self.github.anon)
        self.assertTrue(p.ASSET.fullmatch(link))
        self.assertFalse(p.ASSET.fullmatch(p.BASE + 'wa-2/atlas.zip'))
        self.assertFalse(p.ASSET.fullmatch(link + '?alternate'))

    def test_incorrect_signed_atlas_never_writes(self):
        for invalid in ({'sha256': '0' * 64}, {'size': 1}, {'size': True}, {'extra': True}):
            self.bind_atlas(**invalid)
            with self.subTest(invalid=invalid), self.assertRaisesRegex(RuntimeError, 'atlas'):
                self.invoke()
        self.assertTrue(all(method == 'GET' for method, _ in self.github.calls))
        self.assertFalse(self.github.drafts)

    def test_anonymous_atlas_corruption_blocks_channel_and_recheck(self):
        self.bind_atlas()
        link = p.BASE + 'wa-1-database/atlas.zip'
        self.github.reject = link
        with self.assertRaisesRegex(RuntimeError, 'public integrity'):
            self.invoke()
        self.assertIsNone(self.github.last)
        self.github.reject = None
        self.invoke()
        self.github.reject = link
        with self.assertRaisesRegex(RuntimeError, 'public integrity'):
            p.publish(self.root, None, COMMIT, self.key.public_key().public_bytes_raw(), phase='confirm')

    def test_alternatives_are_rechecked_and_sharded_before_channel(self):
        # Pure fixture. The fake origin intercepts all release and public reads.
        import manifest
        import object_delta
        import random
        import change_plan
        from protocol import Refused

        feed, prior = self.root/'feed', self.root/'prior'
        def add(folder, raw):
            data = gzip.compress(raw, compresslevel=5, mtime=0)
            (folder/'objects').mkdir(parents=True, exist_ok=True)
            (folder/'objects'/(p.sha(data)+'.gz')).write_bytes(data)
            return dict(sha256=p.sha(data), size=len(data), raw_sha256=p.sha(raw),
                        raw_size=len(raw), bounds=[117,-36,118,-35])
        names = json.loads((self.root/'manifest.json').read_bytes())['signed']['files']
        name = 'features/35-117.jsonl'
        base = random.Random(9).randbytes(32000)
        old = {'files':{k:add(prior, base if k==name else k.encode()) for k in names}}
        inv = dict(graph={}, osm='2026-12-12',
                   files={k:add(feed, b'changed'+base[7:] if k==name else k.encode()) for k in names})
        report = change_plan.compare(old, inv)
        recipes, projection = object_delta.prepare(old, inv, report, prior, feed)
        self.assertEqual(projection['patches'], 1)
        self.assertFalse(report['reasons'])
        args = (inv, old, dict(test=True), COMMIT, feed)
        with self.assertRaisesRegex(Refused, 'delta plan changed'):
            manifest.assemble(*args, self.root/'fail', self.key.sign, self.key.public_key().public_bytes_raw(),
                              donors=prior, expected_deltas=dict(projection, payload_bytes=0))
        self.root = self.root/'bundle'
        result = manifest.assemble(*args, self.root, self.key.sign, self.key.public_key().public_bytes_raw(),
                                   donors=prior, expected_deltas=projection)
        self.assertEqual(result['new_objects'],len(names)+1)
        self.assertEqual(result['new_compressed_bytes'],
                         sum(f.stat().st_size for f in (self.root/'objects').iterdir()))
        doc = json.loads((self.root/'manifest.json').read_bytes())['signed']
        self.assertEqual(doc['deltas'], recipes)
        offer = next(iter(recipes.values()))['patch']
        file = self.root/'objects'/(offer['sha256']+'.gz')
        valid = file.read_bytes()
        file.write_bytes(b'x'*len(valid))
        with self.assertRaisesRegex(p.protocol.Refused, 'SHA-256'):
            self.invoke()
        self.assertFalse(self.github.calls)
        file.write_bytes(valid)
        self.invoke()
        self.assertEqual(self.github.downloads[offer['url']], valid)
        self.assertIn(doc['files'][name]['url'],self.github.downloads)
        self.assertEqual(self.github.patch_order, ['wa-1-database', 'wa-1-1','wa-1-2','wa-1','wa-1-channel'])

    def test_channel_last_and_reuse(self):
        result = self.invoke()
        self.assertEqual(result, p.WEB + 'tag/wa-1-channel')
        self.assertEqual(self.github.patch_order, ['wa-1-database', 'wa-1-1', 'wa-1', 'wa-1-channel'])
        self.assertEqual(self.github.anon[-1], p.LATEST)
        previous = p.sha(self.github.downloads[p.LATEST])
        self.generation(2, deletion=True)
        self.invoke(previous)
        self.assertEqual(self.github.anon.count(self.url), 1)
        self.assertEqual(self.github.patch_order[-2:], ['wa-2', 'wa-2-channel'])
        with self.assertRaises(RuntimeError):
            self.invoke(previous)

    def test_missing_immutable_dependency_stops_promotion(self):
        self.invoke()
        previous = p.sha(self.github.downloads[p.LATEST])
        self.generation(2, deletion=True)
        self.github.drafts[2]['immutable'] = False
        with self.assertRaisesRegex(RuntimeError, 'Missing immutable dependency'):
            self.invoke(previous)
        self.assertEqual(self.github.patch_order[-1], 'wa-1-channel')

    def test_no_change_rejected_before_new_draft(self):
        self.invoke()
        previous = p.sha(self.github.downloads[p.LATEST])
        self.generation(2)
        with self.assertRaisesRegex(RuntimeError, 'No content changes'):
            self.invoke(previous)
        self.assertEqual(len(self.github.drafts), 4)

    def test_interrupted_upload_resumes_without_duplicate(self):
        original = self.github.call
        def uncertain(path, *args, **kwargs):
            response = original(path, *args, **kwargs)
            if kwargs.get('upload'):
                raise RuntimeError('connection closed after server accepted upload')
            return response
        with patch.object(self.github, 'call', side_effect=uncertain), self.assertRaises(RuntimeError):
            self.invoke()
        self.assertEqual(self.github.patch_order, [])
        self.invoke()
        self.assertEqual(self.github.patch_order, ['wa-1-database', 'wa-1-1', 'wa-1', 'wa-1-channel'])

    def test_anonymous_corruption_blocks_latest_and_retry_reconciles(self):
        self.github.reject = p.BASE + 'wa-1/manifest.json'
        with self.assertRaises(RuntimeError):
            self.invoke()
        self.assertIsNone(self.github.last)
        self.github.reject = None
        self.invoke()
        self.assertEqual(self.github.patch_order, ['wa-1-database', 'wa-1-1', 'wa-1', 'wa-1-channel'])

    def test_stale_first_publication_does_not_commit(self):
        with patch.object(self.github, 'previous',
                          side_effect=[set(), RuntimeError('other publisher won')]) as guard:
            with self.assertRaises(RuntimeError):
                self.invoke()
            self.assertEqual(guard.call_count, 2)
        self.assertIsNone(self.github.last)
        self.assertEqual(self.github.patch_order, ['wa-1-database', 'wa-1-1', 'wa-1'])

    def test_wrong_pinned_key_or_commit_stops_before_network(self):
        with self.assertRaises(InvalidSignature):
            p.publish(self.root, None, COMMIT, Ed25519PrivateKey.generate().public_key().public_bytes_raw())
        with self.assertRaises(RuntimeError):
            p.publish(self.root, None, 'b' * 40, self.key.public_key().public_bytes_raw())
        self.assertFalse(self.github.calls)

    def test_bad_preflight_never_writes(self):
        for attr, bad in [('protected', False), ('visible', False), ('enabled', False), ('head', 'b' * 40)]:
            with patch.object(self.github, attr, bad), self.assertRaises(RuntimeError):
                self.invoke()
        self.assertTrue(all(method == 'GET' for method, _ in self.github.calls))
        obj, = (self.root / 'objects').glob('*.gz')
        obj.write_bytes(b'invalid')
        with self.assertRaises(p.protocol.Refused):
            self.invoke()
        self.assertEqual(self.github.patch_order, [])


class TransportTests(unittest.TestCase):
    def test_cdn_redirect_requires_https_and_approved_host(self):
        for url in ('https://example.org/a', 'http://github.com/foo', 'https://x@github.com/'):
            with patch.object(p, 'session') as session, self.assertRaises(RuntimeError):
                get = session.return_value.__enter__.return_value.get
                resp = get.return_value.__enter__.return_value
                resp.is_redirect = True
                resp.headers = {'Location': url}
                p.public_bytes(p.LATEST, 42)
                self.assertEqual(get.call_count, 1)

    def test_unauthenticated_read_and_size_cap(self):
        with patch.object(p, 'session') as session:
            get = session.return_value.__enter__.return_value.get
            resp = get.return_value.__enter__.return_value
            resp.is_redirect, resp.status_code, resp.headers = False, 200, {'Content-Length': '3'}
            resp.iter_content.return_value = [b'123']
            self.assertEqual(p.public_bytes(p.LATEST, 3, p.sha(b'123'), 3), b'123')
            self.assertNotIn('Authorization', get.call_args.kwargs['headers'])
            self.assertFalse(get.call_args.kwargs['allow_redirects'])
            with self.assertRaises(RuntimeError):
                p.public_bytes(p.LATEST, 2)

    @patch.object(p.time, 'sleep')
    def test_authenticated_redirect_rate_limit_and_write_error_stop(self, sleep):
        for status in (302, 403, 429, 502):
            with patch.object(p.os, 'environ', {'WA_PUBLISH_TOKEN': 'synthetic-only'}), \
                    patch.object(p, 'session') as s, self.assertRaises(RuntimeError):
                req = s.return_value.__enter__.return_value.request
                resp = req.return_value.__enter__.return_value
                resp.status_code, resp.headers = status, {'Location': 'https://example.org'}
                try:
                    p.GitHub().call('/releases', 'POST', {})
                finally:
                    self.assertFalse(req.call_args.kwargs['allow_redirects'])
                    self.assertEqual(req.call_count, 1)


if __name__ == '__main__':
    unittest.main()
