"""The relay check does not send shared files or invitations."""
import asyncio as a
import iroh
from engine import ALPN

async def check_link(external=True):
    eps=[]
    report={'local':False,'relay':False,'addresses':0,'problem':''}
    try:
        for i in range(2):
            eps.append(await iroh.Endpoint.bind(iroh.EndpointOptions(
                preset=iroh.preset_minimal(),alpns=[ALPN])))
        one,two=eps
        port=next(x.rsplit(':',1)[1] for x in one.bound_sockets() if x.startswith('0.0.0.0:'))
        addr=iroh.EndpointAddr(one.id(),None,['127.0.0.1:'+port])
        async def server():
            inc=await one.accept_next()
            c=await (await inc.accept()).connect()
            b=await c.accept_bi()
            await b.send().write_all(await b.recv().read_exact(8))
            await c.closed()
        async def client():
            c=await two.connect(addr,ALPN)
            b=await c.open_bi()
            await b.send().write_all(b'nexus-ok')
            report['local']=(await b.recv().read_exact(8)==b'nexus-ok' and str(c.remote_id())==str(one.id()))
            c.close(0,b'')
        await a.wait_for(a.gather(server(),client()),7)
        if external:
            ep=await iroh.Endpoint.bind(iroh.EndpointOptions(preset=iroh.preset_n0(),alpns=[ALPN]))
            eps.append(ep)
            try: await a.wait_for(ep.online(),10)
            except TimeoutError: pass
            report.update(addresses=len(ep.addr().direct_addresses()),relay=bool(ep.addr().relay_url()))
    except Exception as e: report['problem']=str(e)[:190] or type(e).__name__
    finally: await a.gather(*(ep.close() for ep in eps),return_exceptions=True)
    return report

if __name__=='__main__':print(a.run(check_link()))
