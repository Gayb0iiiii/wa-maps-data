"""One-off native transition audit. Does not change the candidate or release gates."""
from collections import Counter
import gzip, json, struct
from pathlib import Path
from hashlib import sha256
import regions

def check(ok, reason):
    if not ok:
        raise ValueError(reason)

def compare(a,b):
    # valhalla/baldr/{graphtileheader,nodeinfo}.h at 5c7f918e, Linux x64.
    check(len(a)==len(b)>=272 and a[16:22]==b'3.9.3\0','size/version')
    check(a[:88]==b[:88] and a[96:272]==b[96:272],'unexpected header')
    count=struct.unpack_from('<Q',a,40)[0]&0x1fffff
    end=272+32*count
    check(end<=len(a) and a[end:]==b[end:],'changes outside node table')
    totals=Counter()
    for pos in range(272,end,32):
        x,y=struct.unpack_from('<QQ',a,pos+8)
        u,v=struct.unpack_from('<QQ',b,pos+8)
        check(a[pos:pos+8]==b[pos:pos+8] and a[pos+24:pos+32]==b[pos+24:pos+32]
              and not ((x^u)&~(511<<40)) and not ((y^v)&~(1<<62)), 'non-zone node changes')
        old=(x>>40&511)|((y>>62&1)<<9)
        new=(u>>40&511)|((v>>62&1)<<9)
        totals[f'{old}->{new}']+=1
    return totals

def audit(work,ref):
    import audit as native
    new=work/'pack/tiles'
    old_tiles=native.snapshot(ref)
    check(old_tiles.keys()==native.snapshot(new).keys(),'tile set')
    inv=json.loads((work/'feed/inventory.json').read_bytes())
    totals=Counter()
    changes=Counter()
    errors=Counter()
    for k in old_tiles:
        a,b=(ref/k).read_bytes(),(new/k).read_bytes()
        check(sha256(b).hexdigest()==inv['files']['tiles/'+k]['raw_sha256'],'target mismatch')
        gz=gzip.compress(a,compresslevel=5,mtime=0)
        inv['files']['tiles/'+k]=dict(sha256=regions.sha(gz),raw_sha256=regions.sha(a),size=len(gz),raw_size=len(a))
        if a[272:]!=b[272:]:changes[k.split('/')[0]]+=1
        try:totals.update(compare(a,b))
        except ValueError as exc:errors[str(exc)]+=1
    digest=regions.sha(regions.emit(inv))
    print('ZONE_AUDIT',json.dumps(dict(control=digest,changed=changes,errors=errors,nodes=totals)),flush=True)
    check(digest=='19ce764250340fcbc95e159b36e2305d2fd46517fec5043d9d5b0ad087155900','unverified control')
    check(not errors,'unexpected byte changes')
