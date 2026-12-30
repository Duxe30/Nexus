"""Last source/destination paths only. No tickets, peer keys or remote commands."""
from pathlib import Path
import sqlite3,os,time

def paths(op,mode='',path='',local=False):
    if os.name!='nt' and 'NEXUS_TEST_DIR' not in os.environ: return []
    root=Path(os.environ.get('NEXUS_TEST_DIR') or os.environ['LOCALAPPDATA'])/'NexusPair'
    root.mkdir(exist_ok=True,parents=True)
    db=sqlite3.connect(root/'recent.sqlite3',timeout=1)
    try:
        with db:
            db.execute('CREATE TABLE IF NOT EXISTS recent(mode TEXT,path TEXT,local INTEGER,stamp INTEGER, PRIMARY KEY(mode,path))')
            if op=='clear': db.execute('DELETE FROM recent')
            if op=='add':
                db.execute('INSERT OR REPLACE INTO recent VALUES(?,?,?,?)',(mode,path,int(local),time.time_ns()))
                db.execute('DELETE FROM recent WHERE rowid NOT IN (SELECT rowid FROM recent ORDER BY stamp DESC LIMIT 8)')
            return [dict(mode=m,path=p,local=bool(l)) for m,p,l in db.execute('SELECT mode,path,local FROM recent ORDER BY stamp DESC')]
    finally: db.close()
