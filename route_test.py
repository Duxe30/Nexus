"""File data stays on direct paths. All connections stay on loopback."""
import asyncio as a, tempfile, socket
from types import SimpleNamespace as NS
from pathlib import Path
import iroh
from direct_link import (decode,endpoint_options,available,binding,invitation,
                         describe,guard,punch,NoDirect,Problem,RELAY,UNREACHABLE)
import engine
from diagnostics import check_link
from unittest.mock import patch

async def test(root):
    ep=await iroh.Endpoint.bind(endpoint_options(coordinate=False))
    try:
        assert ep.addr().relay_url() is None
        assert binding('192.168.1.4:41631')=='0.0.0.0:41631'
        assert binding('[2001:db8::1]:41631')=='[::]:41631'
        for raw in ['x.invalid:443','0.0.0.0:4000','127.0.0.1:4444','224.0.0.1:9999','192.168.0.1:65536','[::1]:9999']:
            try:binding(raw)
            except Problem:pass
            else:raise AssertionError(raw)
        for items in [[],['192.168.1.4:41631']]:
            addr=iroh.EndpointAddr(ep.id(),'https://example.invalid/',items)
            kept=decode(str(iroh.EndpointTicket.from_addr(addr)),False)
            assert kept.relay_url()=='https://example.invalid/' and kept.direct_addresses()==items
            addr=iroh.EndpointAddr(ep.id(),'http://example.invalid/',items)
            t=str(iroh.EndpointTicket.from_addr(addr))
            rx=engine.Session('receive',root,t,False)
            with patch.object(iroh.Endpoint,'bind',side_effect=AssertionError('unexpected bind')) as mock:
                await rx.run()
                assert not mock.called and rx.state['phase']=='Error' and rx.state['error']==RELAY
            assert not list(root.iterdir())
        print('PASS coordinator kept in tickets, insecure coordinator refused before binding or writing')
        try:decode(str(iroh.EndpointTicket.from_addr(iroh.EndpointAddr(ep.id(),None,[]))),False)
        except Problem:pass
        else:raise AssertionError('Empty ticket accepted')
        for ip in ['192.168.1.4','[2001:db8::1]']:
            family=socket.AF_INET6 if '[' in ip else socket.AF_INET
            if family==socket.AF_INET6 and not socket.has_ipv6:continue
            with socket.socket(family,socket.SOCK_DGRAM) as probe:
                try:probe.bind(('::' if '[' in ip else '0.0.0.0',0))
                except OSError:continue
                extra=ip+':'+str(probe.getsockname()[1])
            sender=await iroh.Endpoint.bind(endpoint_options(binding(extra),False))
            try:
                t=invitation(sender,available(sender,extra))['ticket']
                direct=decode(t,False)
                assert direct.relay_url() is None and direct.direct_addresses()==[extra]
                print('PASS fixed UDP bind and IP-only ticket',family.name)
            finally:await sender.close()
        closed=[]
        relay=NS(is_ip=False,is_relay=True,is_selected=True,rtt_ms=42)
        direct=NS(is_ip=True,is_relay=False,is_selected=True,rtt_ms=9)
        paths=[relay]
        c=NS(paths=lambda:paths,close=lambda *args:closed.append(args),close_reason=lambda:closed or None)
        assert describe(c)['route']=='Relay'
        try:await punch(c,.15)
        except NoDirect:pass
        else:raise AssertionError('Session allowed over relay')
        waiting=a.create_task(punch(c,5));await a.sleep(.1);assert not waiting.done()
        paths[:]=[direct,NS(is_ip=False,is_relay=True,is_selected=False,rtt_ms=42)]
        assert (await waiting)['route']=='Direct'
        watch=a.create_task(guard(c));await a.sleep(.25);assert not closed
        paths[:]=[relay];await a.wait_for(watch,2);assert closed
        print('PASS session waits for a direct path and closes if it falls back to the relay')
        t=str(iroh.EndpointTicket.from_addr(iroh.EndpointAddr(ep.id(),None,['127.0.0.1:1'])))
        rx=engine.Session('receive',root,t,True)
        with patch.object(engine,'CONNECT_TIMEOUT',.15):
            await a.wait_for(rx.run(),5)
        assert rx.state['phase']=='Error' and rx.state['error']==UNREACHABLE and rx.state['retries']==0
        print('PASS unavailable direct peer terminates without fallback (shortened test timeout)')
        report=await check_link(external=False)
        assert report['local'] and not report['problem'],report
        print('PASS local Direct diagnostic')
    finally:await ep.close()
if __name__=='__main__':
    with tempfile.TemporaryDirectory() as d:a.run(test(Path(d)))
