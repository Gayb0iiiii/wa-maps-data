import unittest
from zone_audit import compare

class FieldTest(unittest.TestCase):
    def test_every_node_bit(self):
        a=bytearray(305)
        a[16:22]=b'3.9.3\0'
        a[40]=1
        for bit in range(257):
            b=a.copy()
            b[272+bit//8]^=1<<(bit%8)
            if 104<=bit<=112 or bit==190:
                self.assertEqual(sum(compare(a,b).values()),1)
            else:
                with self.assertRaises(ValueError):
                    compare(a,b)
