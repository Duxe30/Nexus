"""Portable offline test suite. Logs only to the local machine."""
import os,subprocess,sys,tempfile,time
from pathlib import Path
ROOT=Path(__file__).resolve().parent
def run():
    native=os.name=='nt'
    suites=['route_test','stun_test','packet_test','helper_test','selftest','checks','reliability','linktest','limit_test','fectest','matrix_test','ui_test','disk_repair','bulk_test','stress_link']
    if '--large' in sys.argv:suites=['large_test']
    if '--4g' in sys.argv:suites=['four_gib_test']
    calling=[(name,[sys.executable,'-B','-u',name+'.py']) for name in suites]
    if len(calling)>1:
        calling.insert(0,('window', [str(ROOT/'Nexus.exe'),'--verify-window'] if native else
                          [sys.executable,'-B','app.py','--verify-window']))
    failures=[]
    with tempfile.NamedTemporaryFile(mode='w',prefix='Nexus-Test-',suffix='.txt',encoding='utf-8',delete=False) as out:
        def say(t):
            out.write(t+'\n');out.flush();print(t,flush=True)
        print('Local report:',str(out.name).encode('ascii','backslashreplace').decode(),flush=True)
        say('NEXUS 1.4.2 Direct beta | '+sys.platform+' | '+time.strftime('%Y-%m-%d %H:%M:%S'))
        for i,(name,cmd) in enumerate(calling,1):
            say('[%d/%d] %s'%(i,len(calling),name))
            env=os.environ.copy()
            if not native:env['QT_QPA_PLATFORM']='offscreen'
            if native and name=='window':env['QT_QPA_PLATFORM']='windows'
            try:
                status=subprocess.run(cmd,cwd=ROOT,env=env,stdout=subprocess.PIPE,stderr=subprocess.STDOUT,
                    timeout=90 if name=='window' else None)
                msg=status.stdout.decode('utf-8','replace').strip()
                if msg:say(msg)
                if status.returncode:raise RuntimeError('exit code '+str(status.returncode))
                if name=='window':say('PASS  '+('Windows EXE startup and Qt window' if native else 'Qt window startup (offscreen, not Windows)'))
            except Exception as e:
                failures.append(name);say('FAILED '+name+' '+str(e))
        say('FAILED: '+', '.join(failures) if failures else 'ALL TESTS PASSED')
        print('Local report:',str(out.name).encode('ascii','backslashreplace').decode())
    return int(bool(failures))
if __name__=='__main__':sys.exit(run())
