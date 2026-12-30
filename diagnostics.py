"""QUIC loopback test, then coordinator and public-address discovery."""
import asyncio as a
import iroh
from direct_link import ALPN,endpoint_options,available,describe,parse,coordinator,open_endpoint

async def check_link(external=True):
    eps=[]
    report={'local':False,'coordinator':False,'nat':'','addresses':0,'problem':''}
    try:
        one,report['nat']=await open_endpoint(local=not external)
        eps.append(one)
        eps.append(await iroh.Endpoint.bind(endpoint_options(coordinate=False)))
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
            assert describe(c)['route']=='Direct'
            b=await c.open_bi()
            await b.send().write_all(b'nexus-ok')
            report['local']=(await b.recv().read_exact(8)==b'nexus-ok' and str(c.remote_id())==str(one.id()))
            c.close(0,b'')
        await a.wait_for(a.gather(server(),client()),7)
        if external:
            report['coordinator']=await coordinator(one)
            candidates=available(one)
            report.update(addresses=len(candidates),public=any(parse(x)[1].is_global for x in candidates))
    except Exception as e: report['problem']=str(e)[:190] or type(e).__name__
    finally: await a.gather(*(ep.close() for ep in eps),return_exceptions=True)
    return report

if __name__=='__main__':print(a.run(check_link()))
