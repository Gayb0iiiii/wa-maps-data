import json,re,pathlib,urllib.parse
d=json.loads(pathlib.Path(__file__).with_name("tracks.json").read_text())
assert d["schema"]==1 and isinstance(d["revision"],int) and d["revision"]>=1
ids=set()
names=set()
for r in d["tracks"]:
    assert r["id"] not in ids and re.fullmatch("[a-z0-9-]+",r["id"])
    ids.add(r["id"])
    name=re.sub("[^a-z0-9]","",r["name"].lower())
    assert name and name not in names
    names.add(name)
    assert -36<=r["lat"]<=-13 and 112<=r["lng"]<=129.1, r
    assert r["kind"] in ["Mapped","Trails WA","Guide"] and r["status"] in ["check","restricted","closed"]
    assert r["point"] in ["Mapped section","Area reference","Guide start"]
    assert r["kind"]!="Mapped" or r.get("way") and r["group"]
    assert all(isinstance(r[k],str) and len(r[k])<=500 for k in 'name region terrain start end access season source grade distance time group aliases'.split())
    u=urllib.parse.urlparse(r["source"])
    assert u.scheme=="https" and u.hostname in ("www.openstreetmap.org","trailswa.com.au","www.4wdingaustralia.com","exploreparks.dbca.wa.gov.au")
print("Verified",len(ids),"entries")
