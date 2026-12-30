"""One QUIC stream per data block. Optional systematic single-erasure XOR code."""
import asyncio as a
import time
import iroh
from storage import check, digest

def parity(chunks,n):
    x=0
    for data in chunks:
        x ^= int.from_bytes(data,'little')
    return x.to_bytes(n,'little')

class Stripe:
    def __init__(self):
        self.fec='auto'
        self.width=4
        self._limit=0.0
        self._changed=a.Event()
        self.next_write=0
        self.loss_window=None
        self.idle_timeout=90

    def choose(self,c,count):
        ss=c.stats()
        sent,lost=ss.udp_tx_datagrams,ss.lost_packets
        old=self.loss_window
        if not old or old[0]!=c.stable_id():
            old=(c.stable_id(),0,0,False)
        active=old[3]
        if sent-old[1]>=100:
            rate=(lost-old[2])/max(1,sent-old[1])
            active=rate>=(.005 if active else .015)
            self.loss_window=(c.stable_id(),sent,lost,active)
        return count>=2 and (self.fec=='on' or (self.fec=='auto' and active))

    @property
    def limit(self):
        return self._limit

    @limit.setter
    def limit(self,value):
        if self._limit!=value:
            self._limit=value
            self.next_write=0
            self._changed.set()
            self._changed=a.Event()

    async def reserve(self,remaining):
        # One clock for every payload and parity lane in this session.
        while self.limit:
            rate=self.limit*1_000_000
            size=min(remaining,524288,max(512,int(rate*.02)))
            signal=self._changed
            now=time.monotonic()
            self.next_write=max(now,self.next_write)+size/rate
            try:
                await a.wait_for(signal.wait(),self.next_write-now)
            except TimeoutError:
                if signal is self._changed:
                    return size
            # Rebook any unsent bytes using the newly applied limit.
        return min(remaining,524288)

    async def push(self,stream,index,data):
        try:
            pos=0
            while pos<len(data):
                size=await self.reserve(len(data)-pos)
                await stream.write_all(data[pos:pos+size])
                pos+=size
            await stream.finish()
        except iroh.IrohError:
            # Receiver may stop a redundant stream once enough blocks are present.
            return

    async def send_group(self,c,tx,ids,session):
        blocks=[]
        for i in ids:
            blocks.append(await a.to_thread(session.plan.source,session.path.parent,i))
        extra=self.choose(c,len(blocks))
        if extra:
            blocks.append(await a.to_thread(parity,blocks,max(map(len,blocks))))
        await tx.write_all(b'E' if extra else b'D')
        streams=[]
        for i in range(len(blocks)):
            lane=await c.open_uni()
            await lane.write_all(bytes([i]))
            streams.append(lane)
        session.update(lanes=len(blocks),fec_active=extra,loss=c.stats().lost_packets)
        await a.gather(*(self.push(st,i,blocks[i]) for i,st in enumerate(streams)))
        session.update(traffic=session.state['traffic']+sum(map(len,blocks[:len(ids)])),
                       redundancy=session.state['redundancy']+(len(blocks[-1]) if extra else 0),
                       blocks=session.state['blocks']+len(ids))

    async def get_group(self,c,rx,ids,session):
        tag=await a.wait_for(rx.read_exact(1),180)
        check(tag in (b'D',b'E'),'Source changed. Request a new invitation.')
        extra=tag==b'E'
        k=len(ids)
        sizes=[session.sink.plan.blocks[i][2] for i in ids]
        if extra: sizes.append(max(sizes))
        session.update(lanes=len(sizes),fec_active=extra,loss=c.stats().lost_packets)
        lanes={}
        async def pull(lane,index):
            try:
                # This timeout measures inactivity, not total transfer time.
                buf=bytearray()
                while len(buf)<sizes[index]:
                    part=await a.wait_for(lane.read(min(262144,sizes[index]-len(buf))),self.idle_timeout)
                    if not part: return index,None
                    buf.extend(part)
                data=bytes(buf)
                if index<k and digest(data)!=session.sink.plan.blocks[ids[index]][3]:
                    return index,None
                return index,data
            except (iroh.IrohError,EOFError,TimeoutError):
                return index,None
        async def commit(index,data,repaired=False):
            # Mark a block complete only after integrity check, write and fsync.
            await a.to_thread(session.sink.store,ids[index],data)
            session.update(done=session.sink.saved,blocks=session.state['blocks']+1,
                           traffic=session.state['traffic']+(0 if repaired else len(data)))
        tasks=[]
        good={}
        try:
            for _ in sizes:
                lane=await a.wait_for(c.accept_uni(),30)
                i=(await a.wait_for(lane.read_exact(1),30))[0]
                check(i<len(sizes) and i not in lanes,'Unexpected stream ID')
                lanes[i]=lane
                tasks.append(a.create_task(pull(lane,i)))
            for task in a.as_completed(tasks):
                i,data=await task
                if data is not None:
                    if i<k: await commit(i,data)
                    else: session.update(redundancy=session.state['redundancy']+len(data))
                    good[i]=data
                if len(good)==k: break
            if len(good)<k: raise EOFError('Too many missing lanes')
        finally:
            for task in tasks:
                if not task.done(): task.cancel()
            await a.gather(*tasks,return_exceptions=True)
            for i,lane in lanes.items():
                if i not in good:
                    try: await lane.stop(0)
                    except iroh.IrohError: pass
        if k in good:
            missing=next(i for i in range(k) if i not in good)
            restored=(await a.to_thread(parity,good.values(),sizes[k]))[:sizes[missing]]
            await commit(missing,restored,True)
            session.update(recovered=session.state['recovered']+1)
