import unittest
from unittest.mock import patch
from publisher_storage import session


class Storage(unittest.TestCase):
    def setUp(self):
        self.env = dict(GITHUB_REF='refs/heads/main', GITHUB_SHA='a'*40,
                        WA_APPROVED_COMMIT='a'*40, WA_EXPECTED='b'*64,
                        WA_SEQUENCE='2', WA_STORAGE_ISSUER='https://fixture.example.workers.dev')

    @patch('publisher_storage.exchange')
    def test_bound_audience(self, exchange):
        session(self.env, 'get', 'pending')
        url = self.env['WA_STORAGE_ISSUER']+'/session/pending/2/'+'b'*64
        exchange.assert_called_once_with(self.env, url, url)

    @patch('publisher_storage.exchange')
    def test_reject_before_identity_request(self, exchange):
        for var in ('GITHUB_SHA', 'GITHUB_REF', 'AWS_SESSION_TOKEN', 'WA_EXPECTED',
                    'WA_SEQUENCE', 'WA_STORAGE_ISSUER'):
            with self.assertRaises(RuntimeError):
                session({**self.env, var:'wrong'}, 'get', 'pending')
        for op, kind in [('get','candidate'), ('put','pending'), ('restore','receipt')]:
            with self.assertRaises(RuntimeError):
                session(self.env, op, kind)
        with self.assertRaises(RuntimeError):
            session(dict(self.env, WA_RECORDED_RECEIPT='a'*64), 'put', 'receipt')
        exchange.assert_not_called()
