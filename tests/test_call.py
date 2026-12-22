"""Full calls over real sockets: a fake kiosk, the bridge, and a server that answers like go2rtc."""
import asyncio, base64, importlib.util, struct, sys, types
from pathlib import Path
from types import SimpleNamespace
import numpy as np
import pytest
from aiohttp import ClientSession, WSMsgType, web

ROOT = Path(__file__).parents[1] / 'custom_components' / 'ring_kiosk_intercom'
# Load the modules without Home Assistant, which only the setup code needs.
pkg = types.ModuleType('rki'); pkg.__path__ = [str(ROOT)]; sys.modules['rki'] = pkg
from rki.audio import OpusToPcm, PcmToOpus
from rki.rtsp import Go2rtcAudio, RtspError, parse_sdp, rtp_payload
from rki.session import RingLine
from rki.vendor.auth import TokenVerifier, issue
from rki.door_bridge import DoorBridge as Bridge

KEY = 'test-key-that-is-long-enough'
SDP = ('v=0\r\no=- 1 1 IN IP4 0.0.0.0\r\ns=go2rtc\r\nt=0 0\r\n'
       'm=audio 0 RTP/AVP 96\r\na=rtpmap:96 OPUS/48000/2\r\na=recvonly\r\na=control:trackID=0\r\n'
       'm=audio 0 RTP/AVP 111\r\na=rtpmap:111 OPUS/48000/2\r\na=sendonly\r\na=control:trackID=1\r\n')


def tone(freq, ms, rate=16000):
    return (np.sin(2 * np.pi * freq * np.arange(rate * ms // 1000) / rate) * 12000).astype('<i2').tobytes()


def pitch(pcm, rate=16000):
    a = np.frombuffer(pcm, '<i2').astype(float)
    return np.argmax(np.abs(np.fft.rfft(a))) * rate / len(a)


class Door:
    """Plays 440 Hz as the street and decodes what is said back."""
    def __init__(self, status='200 OK', sdp=SDP, die_after=None):
        self.status, self.sdp, self.die_after = status, sdp, die_after
        self.heard, self.opened, self.closed, self.requests, self.rtp = b'', 0, 0, [], []

    async def start(self):
        self.server = await asyncio.start_server(self.serve, '127.0.0.1', 0)
        return f'rtsp://user:pa%40ss@127.0.0.1:{self.server.sockets[0].getsockname()[1]}/ring-intercom'

    async def play(self, w):
        enc, seq = PcmToOpus(), 0
        pcm = tone(440, 4000)
        for i in range(0, len(pcm), 640):
            for p in enc.feed(pcm[i:i + 640]):
                rtp = struct.pack('!BBHII', 0x80, 96, seq, seq * 960, 7) + p
                w.write(struct.pack('!cBH', b'$', 0, len(rtp)) + rtp); seq += 1
            if self.die_after and i >= self.die_after:
                return w.close()
            await asyncio.sleep(0.02)

    async def serve(self, r, w):
        self.opened += 1
        dec, player = OpusToPcm(), None
        try:
            while True:
                b = await r.readexactly(1)
                if b == b'$':
                    ch, n = struct.unpack('!BH', await r.readexactly(3))
                    data = await r.readexactly(n)
                    assert ch == 2
                    self.rtp.append(struct.unpack('!BBHII', data[:12]))
                    self.heard += dec.feed(rtp_payload(data))
                    continue
                head = (b + await r.readuntil(b'\r\n\r\n')).decode()
                self.requests.append(head)
                method, cseq = head.split()[0], head.split('CSeq: ')[1].split()[0]
                body = self.sdp if method == 'DESCRIBE' else ''
                extra = ''
                if method == 'SETUP':
                    i = int(head.split('trackID=')[1].split()[0])
                    extra = f'Transport: RTP/AVP/TCP;unicast;interleaved={i*2}-{i*2+1}\r\nSession: abc\r\n'
                w.write(f'RTSP/1.0 {self.status}\r\nCSeq: {cseq}\r\n{extra}Content-Length: {len(body)}\r\n\r\n{body}'.encode())
                if self.status != '200 OK' or method == 'TEARDOWN':
                    return
                if method == 'PLAY':
                    player = asyncio.create_task(self.play(w))
        except (asyncio.IncompleteReadError, ConnectionError):
            pass
        finally:
            if player: player.cancel()
            self.closed += 1; w.close()


class Kiosk:
    """Answers, speaks 1 kHz and records what it hears."""
    def __init__(self):
        self.heard, self.actions, self.talk, self.answer = b'', [], [], True
        self.socket = None

    async def start(self):
        app = web.Application()
        app.router.add_post('/api/intercom/call', self.invite)
        app.router.add_post('/api/intercom/call/{id}', self.signal)
        app.router.add_get('/api/intercom/audio/{id}', self.audio)
        self.runner = web.AppRunner(app); await self.runner.setup()
        site = web.TCPSite(self.runner, '127.0.0.1', 0); await site.start()
        self.port = site._server.sockets[0].getsockname()[1]
        self.client = ClientSession()

    async def tell(self, action):
        token = issue(KEY, self.call, 'echo-show', 'n' + action)
        async with self.client.post(f'http://127.0.0.1:{self.origin}/api/intercom/call/{self.call}',
                                    json={'action': action}, headers={'Authorization': 'Bearer ' + token}) as r:
            assert r.status == 200, await r.text()

    async def tap(self, button='open_door', key=KEY, who='echo-show', call=None, nonce='tap', token=None):
        call = call or self.call
        async with self.client.post(f'http://127.0.0.1:{self.origin}/api/intercom/call/{call}', json={'action': 'custom', 'id': button},
                                    headers={'Authorization': 'Bearer ' + (token or issue(key, call, who, nonce))}) as r:
            return r.status

    async def invite(self, request):
        body = await request.json()
        self.call, self.origin = body['call'], body['from']['port']
        self.buttons = body.get('actions')
        if self.answer:
            asyncio.get_running_loop().call_later(0.1, lambda: asyncio.ensure_future(self.tell('answer')))
        return web.json_response({'status': 'ringing'})

    async def signal(self, request):
        self.actions.append((await request.json())['action'])
        return web.json_response({'ok': True})

    async def speak(self, ws):
        pcm = tone(1000, 4000)
        for i in range(0, len(pcm), 2560):
            await ws.send_bytes(pcm[i:i + 2560]); await asyncio.sleep(0.08)

    async def listen(self, ws):
        self.socket = ws
        speaker = asyncio.create_task(self.speak(ws))
        async for m in ws:
            if m.type == WSMsgType.BINARY: self.heard += m.data
            elif m.type == WSMsgType.TEXT: self.talk.append(m.json())
        speaker.cancel()

    async def audio(self, request):
        ws = web.WebSocketResponse(); await ws.prepare(request)
        await self.listen(ws)
        return ws


@pytest.fixture
async def env(monkeypatch):
    monkeypatch.setattr(Bridge, '_is_lan', staticmethod(lambda request: True))
    made = []
    async def make(door):
        ring = RingLine(await door.start())
        bridge = Bridge(KEY, '127.0.0.1', 0, 'phone-ring-test', 'Front Entrance', ring.publish, ring.notify, call_ended=ring.call_ended)
        ring.bridge = bridge
        await bridge.start()
        kiosk = Kiosk(); await kiosk.start()
        peer = SimpleNamespace(kiosk_id='echo-show', name='Echo Show', address='127.0.0.1', intercom_port=kiosk.port,
                               status='ready', is_phone=False, video=False)
        async def probe(p): pass
        bridge.discovery = SimpleNamespace(peers={'echo-show': peer}, probe=probe, snapshot=lambda: [])
        made.append((ring, bridge, kiosk, door))
        return ring, bridge, kiosk
    yield make
    for ring, bridge, kiosk, door in made:
        await bridge.stop(); await ring.stop()
        await kiosk.client.close(); await kiosk.runner.cleanup(); door.server.close()


async def until(check, seconds=5):
    async with asyncio.timeout(seconds):
        while not check(): await asyncio.sleep(0.02)


async def test_ring_calls_kiosk_and_sound_goes_both_ways(env):
    door = Door(); ring, bridge, kiosk = await env(door)
    await ring.call('echo show')
    assert door.opened == 0                       # Ring stays asleep until someone answers.
    await until(lambda: len(kiosk.heard) > 48000 and len(door.heard) > 48000)
    assert abs(pitch(kiosk.heard[-32000:]) - 440) < 5
    assert abs(pitch(door.heard[-32000:]) - 1000) < 5
    assert kiosk.talk[-1] == {'type': 'talk', 'on': True}
    assert all('Authorization: Basic ' in r for r in door.requests)
    seqs = [x[2] for x in door.rtp]
    assert all((b - a) & 0xFFFF == 1 for a, b in zip(seqs, seqs[1:]))
    assert {(b[3] - a[3]) & 0xFFFFFFFF for a, b in zip(door.rtp, door.rtp[1:])} == {960}
    await kiosk.tell('hangup')
    await until(lambda: door.closed == 1)
    assert door.requests[-1].startswith('TEARDOWN') and bridge.call is None and ring.task is None


async def test_unanswered_never_wakes_ring(env):
    door = Door(); ring, bridge, kiosk = await env(door)
    kiosk.answer = False
    await ring.call(); await asyncio.sleep(0.3); await ring.hang_up()
    assert door.opened == 0 and kiosk.actions == ['cancel']


async def test_hang_up_service_closes_ring(env):
    door = Door(); ring, bridge, kiosk = await env(door)
    await ring.call(); await until(lambda: kiosk.heard)
    await ring.hang_up(); await until(lambda: door.closed == 1)
    assert 'hangup' in kiosk.actions


async def test_ring_dropping_ends_the_kiosk_call(env):
    door = Door(die_after=6400); ring, bridge, kiosk = await env(door)
    await ring.call(); await until(lambda: bridge.call and bridge.call.state == 'in_call')
    await until(lambda: bridge.call is None)
    assert ring.last_error == 'Ring ended the session' and 'hangup' in kiosk.actions


@pytest.mark.parametrize('door,reason', [
    (Door(status='404 Not Found'), 'could not open the stream'), (Door(status='401 Unauthorized'), 'password'),
    (Door(sdp=SDP.split('m=audio 0 RTP/AVP 111')[0]), 'no two-way')])
async def test_go2rtc_failure_ends_call(env, door, reason):
    ring, bridge, kiosk = await env(door)
    await ring.call(); await until(lambda: ring.last_error); await until(lambda: bridge.call is None)
    assert reason in ring.last_error


async def test_kiosk_can_call_the_door(env):
    door = Door(); ring, bridge, kiosk = await env(door)
    kiosk.call, kiosk.origin = 'incoming1', bridge.port
    base = f'127.0.0.1:{bridge.port}/api/intercom'
    async with kiosk.client.post(f'http://{base}/call', headers={'Authorization': 'Bearer ' + issue(KEY, 'incoming1', 'echo-show', 'n1')},
            json={'call': 'incoming1', 'kind': 'call', 'from': {'id': 'echo-show', 'name': 'Echo Show', 'port': kiosk.port, 'tls': False}}) as r:
        assert (await r.json())['status'] == 'ringing'
    await until(lambda: 'answer' in kiosk.actions)
    async with kiosk.client.ws_connect(f'http://{base}/audio/incoming1', params={'token': issue(KEY, 'incoming1', 'echo-show', 'n2')}) as ws:
        task = asyncio.create_task(kiosk.listen(ws))
        await until(lambda: len(kiosk.heard) > 30000 and len(door.heard) > 30000)
        await ring.hang_up(); await until(lambda: door.closed == 1); await task


async def test_announcement_never_reaches_the_street():
    ring = RingLine('rtsp://x/y')
    ring.publish({'type': 'audio', 'pcm': base64.b64encode(b'ab').decode()}, None)
    ring.publish({'type': 'state', 'state': 'listening', 'kind': 'broadcast', 'call_id': 'x'}, None)
    assert not ring.from_kiosk and ring.task is None


async def test_open_door_button(env):
    ring, bridge, kiosk = await env(Door())
    opened = []
    async def open_door(): opened.append(1)
    bridge.open_door = open_door
    await ring.call()
    assert kiosk.buttons == [{'id': 'open_door', 'label': 'Door', 'icon': 'mdi:door-open'}]
    assert await kiosk.tap(nonce='a') == 200              # While it is still ringing.
    await until(lambda: kiosk.heard)
    once = issue(KEY, kiosk.call, 'echo-show', 'b')
    assert await kiosk.tap(token=once) == 200 and len(opened) == 2
    assert await kiosk.tap(token=once) == 403              # A replayed tap.
    assert await kiosk.tap(nonce='c', key='wrong-key-wrong-key') == 403
    assert await kiosk.tap(nonce='d', who='someone-else') == 403
    assert await kiosk.tap(nonce='e', button='other') == 403
    assert await kiosk.tap(nonce='f', call='another-call') == 403
    async def fails(): raise RuntimeError('lock offline')
    bridge.open_door = fails
    assert await kiosk.tap(nonce='g') == 403              # Shown as an error mark.
    assert bridge.call and bridge.call.state == 'in_call'
    bridge.open_door = open_door
    await ring.hang_up()
    assert await kiosk.tap(nonce='h') == 403 and len(opened) == 2


async def test_no_button_without_a_lock(env):
    ring, bridge, kiosk = await env(Door())
    await ring.call()
    assert kiosk.buttons is None and await kiosk.tap() == 403
