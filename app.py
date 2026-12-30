"""In-process desktop controller. A private stdio harness is used for process tests."""
import asyncio as a
import recent, sqlite3, time
import json, os, sys
from pathlib import Path
from engine import Session,binding
from limits import parse_limit
from storage import check, Problem

class App:
    def __init__(self):
        self.job=self.task=None
        self.quit=a.Event()
        self.seen=time.monotonic()
    async def action(self,args):
        act=args['action']
        self.seen=time.monotonic()
        if act in ('recent','clear'):
            return dict(items=await a.to_thread(recent.paths,act))
        j=self.job
        if act=='quit':
            self.quit.set()
        elif act=='start':
            check(not self.task or self.task.done(),'A session is still running')
            path=args['path'].strip().strip('"')
            check(path and Path(path).is_absolute(),'Select an absolute path')
            check(not path.startswith(('\\\\','//')),'Choose a local disk')
            mode=args['mode']
            check(mode in ('send','receive'))
            width=int(args.get('width',4))
            fec=args.get('fec','auto')
            cap=parse_limit(args.get('limit',0))
            check(width in (1,2,4,6,8) and fec in ('on','off','auto'),'Invalid transfer settings')
            j=Session(mode,path,args.get('ticket',''),args['local'] is True)
            j.extra=args.get("extra","").strip() if mode=="send" and not j.local else ""
            binding(j.extra)
            self.job=j
            j.stripe.width,j.stripe.fec,j.stripe.limit=width,fec,cap
            j.review=bool(args.get('review',False))
            self.task=a.create_task(j.run())
            if args.get('remember',False):
                try: await a.to_thread(recent.paths,'add',mode,path,j.local)
                except (OSError,sqlite3.Error): pass
        elif act=='limit':
            check(j and j.mode=='send' and not self.task.done(),'لا توجد جلسة إرسال نشطة.')
            j.stripe.limit=parse_limit(args['limit'])
        elif act=='confirm':
            check(j and j.state['phase']=='Review')
            j.confirmed=True
        elif act=='stop':
            if j:
                j.cancel()
                if not self.task.done() and j.state['phase'] in ('Connecting','Finding IP','Punching'):
                    self.task.cancel()
        elif act in ('approve','deny'):
            check(j and j.state['phase']=='Approve' and args.get('peer')==j.state['peer'],'Peer changed')
            j.accept=act=='approve'
        elif act in ('pause','resume'):
            check(j and j.mode=='receive')
            j.paused=act=='pause'
        elif act!='state':
            raise Problem('Unknown action')
        if j and act=='state' and j.conn and j.state['phase'] not in ('Reconnecting','Waiting','Complete','Stopped','Error'):
            now=time.monotonic()
            if now-getattr(j,'last_stats',0)>.8:
                j.last_stats=now
                try:
                    from engine import describe
                    j.update(loss=j.conn.stats().lost_packets,**describe(j.conn))
                except Exception:
                    pass  # Statistics are optional while a path is closing.
        return dict(**j.state,moved=j.stripe.moved,limit=j.stripe.limit,paused=j.paused,finished=self.task.done()) if j else {}

async def pipe():
    app=App()
    while not app.quit.is_set():
        line=await a.to_thread(sys.stdin.readline)
        if not line:break
        try: reply=await app.action(json.loads(line))
        except Exception as e:reply={'problem':str(e)}
        print(json.dumps(reply),flush=True)
    if app.job:
        app.job.cancel()
        await a.gather(app.task,return_exceptions=True)

if __name__=='__main__':
    if '--pipe-test' in sys.argv: a.run(pipe())
    else:
        from desktop import launch
        raise SystemExit(launch())
