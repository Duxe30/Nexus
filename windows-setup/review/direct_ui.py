import time,os,tempfile,socket
from pathlib import Path
from desktop import application,Window
from direct_link import decode,RELAY
import iroh

with tempfile.TemporaryDirectory() as d:
    os.environ['NEXUS_TEST_DIR']=d
    root=Path(d)
    src=root/'private.dat';src.write_bytes(os.urandom(65536))
    dest=root/'out';dest.mkdir()
    app=application()
    w=Window(False);r=Window(False)
    def until(test):
        end=time.monotonic()+25
        while not test():
            app.processEvents()
            if time.monotonic()>end:raise TimeoutError(w.issue.text()+r.issue.text())
            time.sleep(.03)
    try:
        w.show();r.show()
        w.tabs[2].click();app.processEvents()
        w.grab().save('settings-test.png')
        w.extra.setText('invalid')
        w.tabs[0].click();w.path.setText(str(src));w.start.click()
        assert w.warning.text() and not w.active
        with socket.socket(socket.AF_INET,socket.SOCK_DGRAM) as probe:
            probe.bind(('0.0.0.0',0))
            manual='192.168.1.44:'+str(probe.getsockname()[1])
        w.extra.setText(manual);w.start.click()
        until(lambda:w.copy.isVisible())
        t=decode(w.ticket.text(),False)
        assert t.direct_addresses()==[manual]
        assert 'مباشر فقط' in w.route.text() and 'UDP' in w.tip.text()
        print('PASS network window validates manual IP and puts the specified IP in the invitation')
        mixed=str(iroh.EndpointTicket.from_addr(iroh.EndpointAddr(t.id(),'http://example.invalid/',[manual])))
        r.tabs[1].click();r.invite.setText(mixed);r.path.setText(str(dest));r.start.click()
        until(lambda:r.last.get('phase')=='Error')
        assert r.issue.text()==RELAY and not list(dest.iterdir())
        print('PASS desktop receiver explains an insecure coordinator address before destination writes')
        r.back.click();w.back.click()
        until(lambda:not w.active and not r.active)
        w.tabs[3].click();w.diag.click()
        until(lambda:w.diag.isEnabled())
        assert 'نجح' in w.result.text()
        print('PASS network diagnostic UI')
    finally:
        for wnd in [w,r]:wnd.shutdown();wnd.hide()
