"""A small two-way RTSP client for go2rtc's own server (TCP, Opus only)."""
import asyncio
import base64
import secrets
import struct
from contextlib import suppress
from urllib.parse import parse_qsl, unquote, urlencode, urlsplit

IO_TIMEOUT = 5
# go2rtc only answers DESCRIBE after Ring has accepted the live session.
DESCRIBE_TIMEOUT = 20


class RtspError(Exception):
    """go2rtc refused, or the stream has no two-way Opus audio."""


def parse_sdp(text):
    """Return audio tracks as (control, payload type, codec, direction)."""
    tracks, current = [], None
    for line in text.splitlines():
        line = line.strip()
        if line.startswith('m='):
            parts = line[2:].split()
            current = {'kind': parts[0], 'pt': int(parts[3]), 'codec': '', 'dir': '', 'control': ''}
            tracks.append(current)
        elif current is None:
            continue
        elif line.startswith('a=rtpmap:'):
            pt, codec = line[9:].split(' ', 1)
            if int(pt) == current['pt']:
                current['codec'] = codec.split('/')[0].lower()
        elif line.startswith('a=control:'):
            current['control'] = line[10:]
        elif line in ('a=sendonly', 'a=recvonly', 'a=sendrecv'):
            current['dir'] = line[2:]
    return [t for t in tracks if t['kind'] == 'audio']


def rtp_payload(packet):
    """Strip the RTP header, CSRCs, extension and padding."""
    if len(packet) < 12 or packet[0] >> 6 != 2:
        return b''
    start, end = 12 + 4 * (packet[0] & 15), len(packet)
    if packet[0] & 0x10:
        if end < start + 4:
            return b''
        start += 4 + 4 * struct.unpack_from('!H', packet, start + 2)[0]
    if packet[0] & 0x20:
        end -= packet[-1]
    return packet[start:end] if end > start else b''


class Go2rtcAudio:
    """One live session. on_audio gets each Opus packet heard at the door."""

    def __init__(self, url, on_audio):
        parts = urlsplit(url)
        self.host, self.port = parts.hostname, parts.port or 8554
        self.auth = None
        if parts.username is not None:
            pair = f'{unquote(parts.username)}:{unquote(parts.password or "")}'
            self.auth = 'Basic ' + base64.b64encode(pair.encode()).decode()
        keep = [(k, v) for k, v in parse_qsl(parts.query) if k not in ('audio', 'video', 'backchannel')]
        self.base = f'rtsp://{self.host}:{self.port}{parts.path}'
        self.url = self.base + '?' + urlencode([*keep, ('audio', 'opus'), ('backchannel', '1')])
        self.on_audio = on_audio
        self.reader = self.writer = None
        self.cseq = 0
        self.session = None
        self.listen_channel = self.talk_channel = self.talk_pt = None
        self.seq = secrets.randbelow(1 << 15)
        self.timestamp = secrets.randbelow(1 << 31)
        self.ssrc = secrets.randbits(32) | 1

    async def _request(self, method, url, headers=None, wait=IO_TIMEOUT):
        self.cseq += 1
        lines = [f'{method} {url} RTSP/1.0', f'CSeq: {self.cseq}', 'User-Agent: ring-kiosk-intercom']
        if self.auth:
            lines.append(f'Authorization: {self.auth}')
        if self.session:
            lines.append(f'Session: {self.session}')
        lines += [f'{k}: {v}' for k, v in (headers or {}).items()]
        self.writer.write(('\r\n'.join(lines) + '\r\n\r\n').encode())
        async with asyncio.timeout(wait):
            await self.writer.drain()
            return await self._response(method)

    async def _response(self, method):
        while (first := await self.reader.readexactly(1)) == b'$':
            _, size = struct.unpack('!BH', await self.reader.readexactly(3))
            await self.reader.readexactly(size)
        head = (first + await self.reader.readuntil(b'\r\n\r\n')).decode('utf-8', 'replace')
        status, *rest = head.split('\r\n')
        fields = {k.strip().lower(): v.strip() for k, _, v in (r.partition(':') for r in rest) if k}
        body = await self.reader.readexactly(int(fields.get('content-length', 0)))
        code = status.split(' ')[1]
        if code != '200':
            reason = {'401': 'go2rtc wants a username and password',
                      '404': 'go2rtc could not open the stream (wrong name, or Ring refused)'}
            raise RtspError(reason.get(code, f'go2rtc answered {code} to {method}'))
        if 'session' in fields:
            self.session = fields['session'].split(';')[0]
        return fields, body.decode('utf-8', 'replace')

    async def open(self):
        async with asyncio.timeout(IO_TIMEOUT):
            self.reader, self.writer = await asyncio.open_connection(self.host, self.port)
        _, sdp = await self._request('DESCRIBE', self.url, {'Accept': 'application/sdp'}, DESCRIBE_TIMEOUT)
        opus = [t for t in parse_sdp(sdp) if t['codec'] == 'opus' and t['control']]
        # go2rtc marks its backchannel "sendonly", as ONVIF cameras do.
        listen = next((t for t in opus if t['dir'] != 'sendonly'), None)
        talk = next((t for t in opus if t['dir'] == 'sendonly'), None)
        if listen is None or talk is None:
            raise RtspError('this go2rtc stream has no two-way Opus audio')
        self.listen_channel = await self._setup(listen)
        self.talk_channel = await self._setup(talk)
        self.talk_pt = talk['pt']
        await self._request('PLAY', self.base)

    async def _setup(self, track):
        control = track['control']
        url = control if control.startswith('rtsp://') else f'{self.base}/{control}'
        number = control.rsplit('=', 1)[-1]
        channel = int(number) * 2 if number.isdigit() else 0
        fields, _ = await self._request(
            'SETUP', url, {'Transport': f'RTP/AVP/TCP;unicast;interleaved={channel}-{channel + 1}'})
        _, _, given = fields.get('transport', '').partition('interleaved=')
        return int(given.split('-')[0]) if given else channel

    async def run(self):
        """Deliver audio until go2rtc closes the connection."""
        while True:
            try:
                first = await self.reader.readexactly(1)
                if first != b'$':
                    # A stray RTSP reply between media packets.
                    await self.reader.readuntil(b'\r\n\r\n')
                    continue
                channel, size = struct.unpack('!BH', await self.reader.readexactly(3))
                packet = await self.reader.readexactly(size)
            except (asyncio.IncompleteReadError, ConnectionError):
                return
            if channel == self.listen_channel and (payload := rtp_payload(packet)):
                self.on_audio(payload)

    async def send(self, opus):
        header = struct.pack('!BBHII', 0x80, 0x80 | self.talk_pt, self.seq, self.timestamp, self.ssrc)
        self.seq = (self.seq + 1) & 0xFFFF
        self.timestamp = (self.timestamp + 960) & 0xFFFFFFFF
        packet = header + opus
        self.writer.write(struct.pack('!cBH', b'$', self.talk_channel, len(packet)) + packet)
        async with asyncio.timeout(IO_TIMEOUT):
            await self.writer.drain()

    async def close(self):
        """Dropping the last viewer is what makes go2rtc end the Ring session."""
        if self.writer is None:
            return
        writer, self.writer = self.writer, None
        with suppress(OSError, RuntimeError):
            if self.session:
                self.cseq += 1
                auth = f'Authorization: {self.auth}\r\n' if self.auth else ''
                writer.write(f'TEARDOWN {self.base} RTSP/1.0\r\nCSeq: {self.cseq}\r\n{auth}'
                             f'Session: {self.session}\r\n\r\n'.encode())
            writer.close()
        with suppress(OSError, TimeoutError):
            async with asyncio.timeout(2):
                await writer.wait_closed()
