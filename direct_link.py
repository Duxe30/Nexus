"""Files travel on direct IP paths only.

A public iroh relay carries the QUIC handshake and the hole-punching messages.
Two peers behind NAT cannot learn or open each other's address without it.
Nothing about the shared files is sent until both sides have selected an IP path,
and a session whose direct path is lost is closed instead of falling back.
"""
import asyncio as a
import ipaddress, time
import iroh
import packet_size,public_addr
from storage import check,Problem

ALPN=b'nexus/direct/6'
LANE=b'nexus/lane/6'      # Extra connections of an approved session.
PUNCH_TIME=10
BAD='أدخل عنوان IP صالحاً ومنفذ UDP بين 1024 و65535. مثال 192.168.1.10:41631'
NO_PATH='لا يوجد عنوان متاح للاتصال المباشر. تحقق من الشبكة أو أدخل عنوان المرسل ومنفذه في إعدادات النقل.'
RELAY='عنوان خادم التنسيق في الدعوة غير صالح. اطلب دعوة جديدة.'
UNREACHABLE='تعذّر الوصول إلى المرسل. تأكّد أن نافذة المرسل مفتوحة على «بانتظار المستلم»، وأن الجهازين على نفس الإصدار، وأن الدعوة هي الأخيرة.'
VARIES='شبكة هذا الجهاز تغيّر المنفذ لكل وجهة (Symmetric NAT) وهذا يمنع المسار المباشر غالباً. بدّل شبكة هذا الجهاز، أو فعّل UPnP أو توجيه منفذ UDP على الراوتر. لم يُرسل أي ملف.'
BLOCKED='وصلنا للطرف الآخر لكن الشبكتين لم تسمحا بفتح مسار مباشر. جرّب من جديد، أو بدّل شبكة أحد الجهازين (مثلاً نقطة اتصال من الهاتف)، أو فعّل UPnP أو توجيه منفذ UDP على راوتر المرسل. لم يُرسل أي ملف.'

class NoDirect(Exception):
    """Peers can signal, but no IP path opened in time."""

def endpoint_options(bind=None,coordinate=True):
    mode=iroh.RelayMode.default_mode() if coordinate else iroh.RelayMode.disabled()
    return iroh.EndpointOptions(preset=iroh.preset_minimal(),relay_mode=mode,
                                alpns=[ALPN,LANE],bind_addr=bind)

def parse(raw,manual=False,local=False):
    host,sep,port=raw.strip().rpartition(':')
    try:
        if not sep or not port.isascii() or not port.isdigit() or '%' in host:raise ValueError()
        if host.startswith('[') and host.endswith(']'):
            ip=ipaddress.IPv6Address(host[1:-1])
            if ip.ipv4_mapped is not None:raise ValueError()
        else: ip=ipaddress.IPv4Address(host)
        port=int(port)
        if not (1024 if manual else 1)<=port<=65535:raise ValueError()
        if ip.is_multicast or ip.is_unspecified or ip.is_reserved or ip.is_link_local or ip.is_loopback!=local:
            raise ValueError()
    except ValueError: raise Problem(BAD if manual else NO_PATH)
    return (f'[{ip}]:{port}' if ip.version==6 else f'{ip}:{port}',ip,port)

def binding(extra):
    if not extra:return None
    _,ip,port=parse(extra,manual=True)
    return ('[::]:' if ip.version==6 else '0.0.0.0:')+str(port)

def decode(ticket,local):
    try:addr=iroh.EndpointTicket.from_string(ticket).endpoint_addr()
    except Exception:raise Problem('Invalid invitation. Copy the full code.')
    relay=addr.relay_url()
    items=addr.direct_addresses()
    check(items or relay,NO_PATH)
    check(not relay or relay.startswith('https://'),RELAY)
    if local:check(not relay and items and all(x.startswith('127.0.0.1:') for x in items),'Use a local invitation for this test')
    safe=[parse(x,local=local)[0] for x in items]
    return iroh.EndpointAddr(addr.id(),relay,safe)

def available(ep,extra=''):
    if extra:
        item,ip,port=parse(extra,manual=True)
        check(binding(extra) in ep.bound_sockets(),'منفذ UDP المطلوب غير متاح. تحقق من المنفذ ثم حاول مرة أخرى.')
        return [item]
    items=[]
    for item in ep.addr().direct_addresses():
        try:items.append(parse(item)[0])
        except Problem:continue
    return sorted(set(items))

async def addresses(ep,extra='',local=False):
    if local:
        port=next(x.rsplit(':',1)[-1] for x in ep.bound_sockets() if x.startswith('0.0.0.0:'))
        return ['127.0.0.1:'+port]
    if extra:await ep.add_external_addr(parse(extra,manual=True)[0])
    # The relay also reports this computer's public address and port.
    await coordinator(ep)
    for _ in range(30):
        items=available(ep,extra)
        if items:return items
        if ep.addr().relay_url():return []
        await a.sleep(.1)
    raise Problem(NO_PATH)

async def open_endpoint(bind=None,local=False):
    """Bind, advertising the public address STUN reports for the same port."""
    async def ready(address):
        ep=await iroh.Endpoint.bind(endpoint_options(address,not local))
        # At once, before iroh sends its first oversized probe.
        if not local:packet_size.limit(ep.bound_sockets())
        return ep
    if local or bind:return await ready(bind),''
    seen=await a.to_thread(public_addr.discover)
    try:ep=await ready('0.0.0.0:%d'%seen['port'])
    except iroh.IrohError:return await ready(None),seen['nat']
    if seen['address']:await ep.add_external_addr(seen['address'])
    return ep,seen['nat']

class Sizes:
    """Keeps the packet limit in place for the life of one endpoint."""
    def __init__(self,ep,known=()):
        self.ep=ep
        self.known=list(known)      # Peer addresses from the invitation.
        self.failed=False           # The last attempt opened no direct path.
        self.handles=()
        self.fragment=False
    async def apply(self,c=None):
        active=[p.remote_addr for p in c.paths() if p.is_ip] if c else []
        def work():
            self.fragment=any(map(packet_size.restricted,active or self.known)) or (self.failed and not active)
            self.handles=packet_size.limit(self.ep.bound_sockets(),self.handles,self.fragment)
        await a.to_thread(work)

async def coordinator(ep,seconds=10):
    """Wait for the relay, then briefly for the public address it reports."""
    try:await a.wait_for(ep.online(),seconds)
    except TimeoutError:return False
    for _ in range(20):
        if any(parse(x)[1].is_global for x in available(ep)):break
        await a.sleep(.1)
    return True

def invitation(ep,items,local=False):
    relay=None if local else ep.addr().relay_url()
    addr=iroh.EndpointAddr(ep.id(),relay,items)
    return dict(ticket=str(iroh.EndpointTicket.from_addr(addr)),coordinated=bool(relay),
                public_ip=any(parse(x)[1].is_global for x in items if not x.startswith('127.')),
                ports=', '.join(sorted(set(x.rsplit(':',1)[1] for x in items))))

def describe(c):
    paths=c.paths()
    selected=next((p for p in paths if p.is_selected),None)
    return dict(route='' if not selected else 'Direct' if selected.is_ip else 'Relay',
                rtt=selected.rtt_ms if selected else None,ip_paths=sum(p.is_ip for p in paths))

async def punch(c,seconds):
    """Hold the session until iroh moves it from the relay to an IP path."""
    end=time.monotonic()+seconds
    while True:
        info=describe(c)
        if info['route']=='Direct':return info
        if c.close_reason() is not None:raise EOFError('Closed before a direct path opened')
        if time.monotonic()>=end:raise NoDirect()
        await a.sleep(.05)

async def guard(c):
    """Close rather than let file data continue over the relay."""
    while c.close_reason() is None:
        if describe(c)['route']=='Relay':
            c.close(2,b'direct path lost')
            return
        await a.sleep(.1)
