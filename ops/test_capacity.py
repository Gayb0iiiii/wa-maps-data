from pathlib import Path
import re
import sqlite3
import unittest


class Capacity(unittest.TestCase):
    def test_single_atomic_reservation_and_replay(self):
        root=Path(__file__).parent
        db=sqlite3.connect(':memory:')
        self.addCleanup(db.close)
        db.executescript((root/'capacity.sql').read_text())
        sql=re.search("const capacitySQL='([^']+)'",(root/'publisher-issuer.mjs').read_text())[1]
        size=3*768*1024**2+2*4096
        def reserve(n,digest,budget):
            db.execute(sql,(n,digest,size,size,budget))
        reserve(1,'a'*64,size-1)
        self.assertFalse(db.execute('SELECT * FROM capacity').fetchall())
        reserve(1,'a'*64,size)
        reserve(1,'a'*64,size)
        reserve(1,'b'*64,size*2)
        reserve(2,'b'*64,2*size-1)
        self.assertEqual(db.execute('SELECT * FROM capacity').fetchall(),[(1,'a'*64,size)])
        reserve(2,'b'*64,2*size)
        self.assertEqual(db.execute('SELECT SUM(reserved) FROM capacity').fetchone(),(size*2,))
