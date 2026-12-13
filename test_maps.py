import tempfile,time,json
from pathlib import Path
import server as s
def check():
    with tempfile.TemporaryDirectory() as tmp:
        s.root=Path(tmp)
        s.gps=s.root/'gps.json'
        s.pack=Path(__file__).resolve().parent/'pack'
        s.init()
        client=s.app.test_client()
        def call(path,data=None):
            r=client.open('/'+path,method='GET' if data is None else 'POST',base_url='http://127.0.0.1',headers={'X-WA':'local'},**({'data':data} if isinstance(data,bytes) else {'json':data}))
            assert r.status_code==200,(path,r.status_code)
            return r.json if r.is_json else r.data
        with s.maps() as c:
            assert c.execute('pragma quick_check').fetchone()==('ok',)
            assert c.execute("select count(*) from features where kind='4wd'").fetchone()[0]>0
        assert call('near?a=-35.02&b=117.88')[0][0]<150
        assert call('find?q=Albany')[0][0]=='Albany'
        assert call('view?b=117.86,-35.06,117.9,-35,14')['land']
        for dest in [[-34.96,117.35],[-31.95,115.86],[-17.96,122.24],[-15.77,128.74]]:
            r=call('route',dict(points=[[-35.026,117.883],dest]))
            assert r['km']>40 and len(r['steps'])>2 and abs(r['shape'][-1][0]-dest[0])<.02
            print(dest,r['km'],'km',len(r['steps']),'instructions')
        def feed(t,a):
            s.gps.write_text(json.dumps(dict(payload=dict(fix=dict(lat=a,lng=117.883,fixTs=t*1000)))))
        now=time.time()
        feed(now-25,-35);assert not s.fix()
        feed(now,-35);call('record',dict(start=True));s.sample();s.sample()
        s.init();assert call('state')['active']==1
        feed(now+1,-35.001);s.sample()
        call('record',dict(start=False))
        assert len(call('track/1'))==2
        assert call('import',call('export/1.gpx'))['id']==2
        assert len(call('track/2'))==2
        print('Map, search, routes, GPS freshness, recovery and GPX checks passed')
if __name__=='__main__':check()
