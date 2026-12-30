"""Desktop integration: use real controls, no HTTP or browser. Private temporary storage."""
import os,tempfile,time,sys
os.environ['QT_QPA_PLATFORM']='offscreen'
from desktop import application,Window,QApplication,QPushButton
from selftest import sha
from pathlib import Path
def run():
    with tempfile.TemporaryDirectory() as d:
        os.environ['NEXUS_TEST_DIR']=d
        root=Path(d);f=root/'اختبار.bin';f.write_bytes(os.urandom(23*1024*1024+57));dst=root/'inbox';dst.mkdir()
        app=application()
        s=Window(True);r=Window(True)
        def snap(w,name):
            if '--pictures' in sys.argv:w.grab().save('../'+name+'.png')
        def until(predicate,t=75):
            start=time.monotonic()
            while not predicate():
                app.processEvents()
                if time.monotonic()-start>t:
                    raise TimeoutError([w.last.get('phase','')+' '+w.issue.text()+w.warning.text() for w in (s,r)])
                time.sleep(.015)
            app.processEvents()
        try:
            s.show();r.resize(800,590);r.show();app.processEvents()
            for i in [1,2,3,4,0]:
                s.tabs[i].click();app.processEvents()
                assert s.stack.currentIndex()==max(0,i-1)
            s.network.setCurrentIndex(0);snap(s,'main');s.network.setCurrentIndex(1)
            s.path.setText(str(f));s.fec.setCurrentIndex(1);s.cap.setText('-2');s.start.click()
            assert s.warning.text() and not s.active
            s.cap.setText('٤٫٥');assert s.optionsCap.text()=='٤٫٥'
            s.remember.setChecked(True);s.start.click()
            until(lambda:s.copy.isVisible());s.copy.click()
            assert QApplication.clipboard().text().startswith('endpoint')
            r.tabs[1].click();r.path.setText(str(dst));r.start.click()
            assert r.warning.text()
            next(b for b in r.findChildren(QPushButton) if b.text()=='لصق').click()
            assert r.invite.text()==s.ticket.text()
            r.start.click()
            until(lambda:s.accept.isVisible() and r.identity.isVisible())
            assert s.last['peer']==r.last['me']
            print('PASS  Desktop invitation, clipboard paste, empty invitation warning and identity match.')
            snap(s,'match');snap(r,'matchr')
            s.accept.click();until(lambda:r.confirm.isVisible())
            assert not list(dst.iterdir())
            snap(r,'review')
            r.pause.click();until(lambda:r.last.get('paused'))
            r.confirm.click();until(lambda:r.last['phase']=='Paused')
            r.pause.click();until(lambda:r.last['phase']=='Receiving')
            until(lambda:s.last.get('phase')=='Sending')
            assert s.liveBox.isVisible() and not r.liveBox.isVisible() and s.last['limit']==4.5
            snap(s,'live')
            s.liveCap.setText('bad');s.applyButton.click()
            assert s.limitError.isVisible() and s.last['limit']==4.5
            s.liveCap.setText('8');s.applyButton.click()
            until(lambda:s.last['limit']==8 and s.cap.value()==8)
            assert not s.limitError.isVisible()
            until(lambda:r.last['done']>0)
            s.liveCap.setText('0');s.liveCap.returnPressed.emit()
            until(lambda:s.last['limit']==0 and s.cap.value()==0)
            print('PASS  Manual 4.5 MB/s, invalid input rejected, live 8 MB/s then unlimited during transfer.')
            snap(r,'transferring')
            until(lambda:r.last['phase']=='Complete' and s.last['phase']=='Complete')
            assert sha(f)==sha(dst/f.name);snap(r,'done')
            assert r.last['route']=='Direct'
            print('PASS  Confirmation before disk writes, pause, resume, FEC, direct route and SHA-256:',sha(f))
            for w in [r,s]:
                w.back.click();until(lambda:not w.active)
            until(lambda:s.recents.isVisible())
            s.path.clear();s.use_recent()
            assert s.path.text()==str(f)
            s.refresh_recent('clear');until(lambda:not s.recents.isVisible())
            r.invite.setText('bad-code');r.start.click();until(lambda:r.last.get('phase')=='Error')
            assert r.issue.text()
            r.back.click();until(lambda:not r.active)
            print('PASS  Return to setup, recent path reuse/removal, invalid invitation.')
        finally:
            for w in (r,s):w.shutdown();w.hide()
if __name__=='__main__':run()
