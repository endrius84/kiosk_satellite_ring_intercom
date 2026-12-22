"""Convert between Ring's Opus and the kiosk intercom's 16 kHz mono PCM16."""
import av
from av.audio.fifo import AudioFifo
from av.audio.resampler import AudioResampler

KIOSK_RATE = 16000
TICK_BYTES = KIOSK_RATE // 50 * 2      # 20 ms, one Opus packet
KIOSK_FRAME = TICK_BYTES * 4           # 80 ms, what kiosks send each other
OPUS_TICK = 960                        # 20 ms at 48 kHz


def frame_from_pcm(pcm):
    frame = av.AudioFrame(format='s16', layout='mono', samples=len(pcm) // 2)
    frame.sample_rate = KIOSK_RATE
    # The plane may be padded for alignment.
    plane = frame.planes[0]
    plane.update(pcm + bytes(plane.buffer_size - len(pcm)))
    return frame


class OpusToPcm:
    def __init__(self):
        self.codec = av.CodecContext.create('libopus', 'r')
        self.codec.sample_rate = 48000
        self.codec.layout = 'stereo'
        self.resampler = AudioResampler(format='s16', layout='mono', rate=KIOSK_RATE)

    def feed(self, packet):
        out = b''
        for frame in self.codec.decode(av.Packet(packet)):
            frame.pts = None
            for small in self.resampler.resample(frame):
                out += bytes(small.planes[0])[:small.samples * 2]
        return out


class PcmToOpus:
    def __init__(self):
        self.codec = av.CodecContext.create('libopus', 'w')
        self.codec.sample_rate = 48000
        self.codec.layout = 'stereo'
        self.codec.format = 's16'
        self.codec.bit_rate = 48000
        self.codec.options = {'application': 'voip', 'frame_duration': '20'}
        self.codec.open()
        self.resampler = AudioResampler(format='s16', layout='stereo', rate=48000)
        self.fifo = AudioFifo()

    def feed(self, pcm):
        packets = []
        frame = frame_from_pcm(pcm)
        for big in self.resampler.resample(frame):
            big.pts = None
            self.fifo.write(big)
        while (chunk := self.fifo.read(OPUS_TICK)) is not None:
            chunk.pts = None
            packets.extend(bytes(p) for p in self.codec.encode(chunk))
        return packets
