"""Join one kiosk call to one Ring live session."""
import asyncio
import base64
import logging
from contextlib import suppress

from .audio import KIOSK_FRAME, TICK_BYTES, OpusToPcm, PcmToOpus
from .rtsp import Go2rtcAudio, RtspError

_LOGGER = logging.getLogger(__name__)
MAX_BACKLOG = TICK_BYTES * 25          # Never let the voice fall over 0.5 s behind.
PREBUFFER = KIOSK_FRAME


class RingLine:
    """Owns every call of the virtual kiosk, and opens Ring only while one is answered."""

    def __init__(self, rtsp_url, make_audio=Go2rtcAudio):
        self.rtsp_url = rtsp_url
        self.make_audio = make_audio
        self.bridge = None
        self.call_id = None
        self.task = None
        self.from_kiosk = bytearray()
        self.last_error = ''

    # Bridge callbacks -----------------------------------------------------
    def publish(self, event, owner):
        if event.get('type') == 'audio':
            # Announcements have no owner. They must never reach the street.
            if owner is self and self.call_id:
                self.from_kiosk += base64.b64decode(event['pcm'])
                if len(self.from_kiosk) > MAX_BACKLOG:
                    del self.from_kiosk[:len(self.from_kiosk) - MAX_BACKLOG]
        elif event.get('type') == 'state':
            live = (event['state'] in ('connecting', 'in_call') and event.get('kind') == 'call')
            call_id = event['call_id'] if live else None
            if call_id != self.call_id:
                self.call_id = call_id
                if self.task:
                    self.task.cancel()
                    self.task = None
                if call_id:
                    self.from_kiosk.clear()
                    self.task = asyncio.create_task(self._talk(call_id))

    async def notify(self, call):
        """A kiosk is calling the door: pick up."""
        if call.kind == 'call':
            await self.bridge.answer(self, call.call_id)

    async def call_ended(self, call):
        return

    # Call control ---------------------------------------------------------
    def find_kiosk(self, wanted=''):
        peers = list(self.bridge.discovery.peers.values())
        wanted = (wanted or '').strip().casefold()
        if wanted:
            peers = [p for p in peers if wanted in (p.name.casefold(), p.kiosk_id.casefold())]
            if not peers:
                raise ValueError(f'No kiosk called "{wanted}" has been found on the network')
        else:
            peers = [p for p in peers if not p.is_phone]
            if not peers:
                raise ValueError('No kiosk has been found on the network')
        return next((p for p in peers if p.status == 'ready'), peers[0])

    async def call(self, kiosk=''):
        await self.bridge.place_call(self, self.find_kiosk(kiosk).kiosk_id)

    async def hang_up(self):
        await self.bridge.end()

    async def stop(self):
        task, self.task, self.call_id = self.task, None, None
        if task:
            task.cancel()
            await asyncio.gather(task, return_exceptions=True)

    # Audio ----------------------------------------------------------------
    async def _talk(self, call_id):
        self.last_error = ''
        to_kiosk = asyncio.Queue(maxsize=6)
        decoder, encoder = OpusToPcm(), PcmToOpus()
        pending = bytearray()

        def heard(packet):
            try:
                pending.extend(decoder.feed(packet))
            except Exception as err:  # One damaged packet must not end the call.
                _LOGGER.debug('Skipped a Ring audio packet: %s', err)
                return
            while len(pending) >= KIOSK_FRAME:
                if to_kiosk.full():
                    to_kiosk.get_nowait()
                to_kiosk.put_nowait(bytes(pending[:KIOSK_FRAME]))
                del pending[:KIOSK_FRAME]

        door = self.make_audio(self.rtsp_url, heard)
        try:
            await door.open()
            async with asyncio.TaskGroup() as group:
                async def until_closed():
                    await door.run()
                    raise RtspError('Ring ended the session')
                group.create_task(until_closed())
                group.create_task(self._to_ring(door, encoder))
                group.create_task(self._to_kiosk(call_id, to_kiosk))
        except* (RtspError, OSError, TimeoutError, ValueError) as group:
            error = group.exceptions[0]
            while isinstance(error, BaseExceptionGroup):
                error = error.exceptions[0]
            if self.call_id == call_id:
                self.last_error = str(error) or type(error).__name__
                _LOGGER.warning('Ring audio stopped: %s', self.last_error)
        finally:
            # Always leave Ring, even when cancelled: an open session drains its battery.
            await asyncio.shield(door.close())
            if self.call_id == call_id:
                self.bridge._spawn(self._end(call_id))

    async def _end(self, call_id):
        with suppress(ValueError):
            await self.bridge.end(call_id=call_id)

    async def _to_ring(self, door, encoder):
        """Send one packet every 20 ms, silence included, as a live microphone would."""
        loop = asyncio.get_running_loop()
        due, flowing = loop.time(), False
        while True:
            flowing = len(self.from_kiosk) >= (TICK_BYTES if flowing else PREBUFFER)
            if flowing:
                pcm = bytes(self.from_kiosk[:TICK_BYTES])
                del self.from_kiosk[:TICK_BYTES]
            else:
                pcm = bytes(TICK_BYTES)
            for packet in encoder.feed(pcm):
                await door.send(packet)
            due = max(due + 0.02, loop.time() - 0.2)
            await asyncio.sleep(due - loop.time())

    async def _to_kiosk(self, call_id, queue):
        while self.bridge.call and self.bridge.call.state == 'connecting':
            await asyncio.sleep(0.02)
        await self.bridge.set_talk(self, True, call_id=call_id)
        while True:
            pcm = await queue.get()
            await self.bridge.send_pcm(self, base64.b64encode(pcm).decode(), call_id=call_id)
