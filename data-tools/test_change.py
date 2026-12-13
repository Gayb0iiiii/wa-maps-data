"""Build a temporary one-area edit and verify the delta including its size."""
from pathlib import Path
import tempfile,sqlite3,shutil,sys,json
from regions import build,diff
if __name__=='__main__':
    src=Path(sys.argv[1]).resolve()
    old=json.loads(Path(sys.argv[2]).read_text())
    assert not diff(old,old)
    with tempfile.TemporaryDirectory() as work:
        path=Path(work);pack=path/'pack';pack.mkdir()
        for file in ['tiles','date']:(pack/file).symlink_to(src/'pack'/file)
        (path/'web').symlink_to(src/'web')
        shutil.copyfile(src/'pack/map.db',pack/'map.db')
        c=sqlite3.connect(pack/'map.db')
        row=c.execute('select features.rowid from boxes join features on features.rowid=boxes.id where x1>117.875 and x2<117.89 and y1>-35.03 and y2<-35.02 and kind="residential" limit 1').fetchone()
        assert row
        c.execute("update features set info=info||' TEST ONLY' where rowid=?",row);c.commit();c.close()
        build(path,path/'feed')
        new=json.loads((path/'feed/inventory.json').read_text())
        changed=diff(old,new)
        assert set(changed)=={'features/35-117.jsonl'},changed.keys()
        print('Changed only',list(changed),sum(x['size'] for x in changed.values()),'bytes')
