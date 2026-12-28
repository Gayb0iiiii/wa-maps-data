"""Synthetic object fixture shared by pipeline and offline transfer tests."""
import gzip
from pathlib import Path
import tempfile
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
import protocol


class TransferFixture:
    def setUp(self):
        tmp=tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root=Path(tmp.name)
        self.seed=Ed25519PrivateKey.generate()
        self.pin=self.seed.public_key().public_bytes_raw()
        self.feed=self.root/'feed'
        (self.feed/'objects').mkdir(parents=True)
        self.inv=dict(osm='2026-12-12',files={},graph={'dataset_id':'1','build_id':2})
        for name in ['atlas/index.json','atlas/overview.json','land/35-117.jsonl','search/35-117.jsonl',
                     'features/35-117.jsonl','overview/35-117.jsonl','tiles/0/001/423.gph',
                     'tiles/1/021/177.gph','tiles/2/000/316/546.gph']:
            self.add(name,name.encode())

    def add(self,name,raw):
        obj=gzip.compress(raw,compresslevel=5,mtime=0)
        key=protocol.sha(obj)
        (self.feed/'objects'/(key+'.gz')).write_bytes(obj)
        self.inv['files'][name]=dict(sha256=key,size=len(obj),raw_sha256=protocol.sha(raw),
                                    raw_size=len(raw),bounds=[117,-36,118,-35])
