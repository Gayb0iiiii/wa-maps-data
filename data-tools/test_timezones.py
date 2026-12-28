"""No network, geographic downloads, real routes or preinstalled databases."""
from contextlib import contextmanager
import hashlib
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch, MagicMock

import requests

import timezones as tz


class TimezoneTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        self.path = self.root/'new.zip'

    @contextmanager
    def source(self, content=b'zone'):
        with patch.object(tz, 'SHA', hashlib.sha256(content).hexdigest()), \
                patch.object(tz, 'LENGTH', len(content)):
            yield

    @staticmethod
    def response(status, body=b'zone', redirect=None):
        r = MagicMock()
        r.__enter__.return_value = r
        r.status_code = status
        r.is_redirect = redirect is not None
        r.headers = {'Location': redirect, 'Content-Length': str(len(body))}
        r.iter_content.return_value = [body]
        return r

    def test_bad_cache_stops_before_database_creation(self):
        work = self.root/'work'
        work.mkdir()
        with self.source(), patch.object(tz,'fetch') as fetch:
            archive = self.root/(tz.SHA+'.zip')
            archive.write_bytes(b'area')
            with self.assertRaisesRegex(ValueError,'SHA-256'):
                tz.prepare(self.root,work)
            fetch.assert_not_called()
            self.assertEqual(list(work.iterdir()),[])
            self.path.symlink_to(archive)
            with self.assertRaisesRegex(ValueError,'type'):
                tz.verify(self.path)

    def test_retry_verified_download(self):
        with self.source(), patch.object(tz.requests,'Session') as factory, patch.object(tz.time,'sleep') as sleep:
            get = factory.return_value.__enter__.return_value.get
            get.side_effect = [self.response(503), requests.Timeout(), self.response(302,
                redirect='https://release-assets.githubusercontent.com/zone'), self.response(200)]
            tz.fetch(self.path)
            self.assertEqual(self.path.read_bytes(), b'zone')
            self.assertEqual([c.args for c in sleep.call_args_list],[(1,),(2,)])
            self.assertEqual(get.call_count,4)
            self.assertTrue(all(not c.kwargs['allow_redirects'] for c in get.call_args_list))

    def test_untrusted_origin_refused_before_request(self):
        for url in ['https://example.org/', 'http://objects.githubusercontent.com/',
                    'https://objects.githubusercontent.com@example.org/']:
            with self.subTest(url=url), patch.object(tz.requests,'Session') as factory:
                get = factory.return_value.__enter__.return_value.get
                get.return_value = self.response(302,redirect=url)
                with self.assertRaisesRegex(ValueError,'foreign'):
                    tz.fetch(self.path)
                self.assertEqual(get.call_count,1)
                self.assertFalse(self.path.exists())

    def test_reject_unbounded_body(self):
        with self.source(), patch.object(tz.requests,'Session') as factory:
            get = factory.return_value.__enter__.return_value.get
            get.return_value = self.response(200,b'zone')
            get.return_value.iter_content.return_value = [b'zone',b'x']
            with self.assertRaisesRegex(ValueError, 'oversized'):
                tz.fetch(self.path)
            self.assertLessEqual(self.path.stat().st_size,tz.LENGTH)

    def test_persistent_transient_error_bounded(self):
        with patch.object(tz.requests,'Session') as factory, patch.object(tz.time,'sleep') as sleep:
            get = factory.return_value.__enter__.return_value.get
            get.side_effect = requests.Timeout('sensitive signed redirect')
            with self.assertRaisesRegex(RuntimeError,'^timezone asset unavailable$'):
                tz.fetch(self.path)
            self.assertEqual((get.call_count,sleep.call_count),(3,2))
            self.assertFalse(self.path.exists())
