"""Small deterministic signals and a real embedded caption for test_player.

Only mpv is required. The PCM output is written to the test folder, never
to a speaker. The generated Matroska contains a frame from SyncCheck.
"""
from array import array
import math
import statistics
import struct
import subprocess
import sys
import wave


def signal_levels(binary, root, graph=None):
    rate = 48000
    source, target = root / "levels.wav", root / "filtered.wav"
    signals = ((110, .08), (2200, .08), (440, .045), (440, .85))
    if not source.exists():
        with wave.open(str(source), "wb") as f:
            f.setparams((1, 2, rate, 0, "NONE", ""))
            for hz, amplitude in signals:
                data = array("h", (round(32767 * amplitude * math.sin(2 * math.pi * hz * i / rate))
                                   for i in range(rate)))
                if sys.byteorder != "little":
                    data.byteswap()
                f.writeframes(data.tobytes())
    args = [binary, "--no-config", "--load-scripts=no", "--audio-format=s16", "--no-video",
            "--audio-channels=mono", "--audio-samplerate=48000", "--ao=pcm",
            "--ao-pcm-file=" + str(target), "--volume=100", "--no-terminal"]
    if graph:
        args.append("--af=lavfi=[" + graph + "]")
    subprocess.run(args + [str(source)], stdin=subprocess.DEVNULL, check=True, timeout=10, cwd=root,
                   creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    with wave.open(str(target), "rb") as f:
        assert (f.getnchannels(), f.getsampwidth(), f.getframerate()) == (1, 2, rate)
        samples = array("h", f.readframes(f.getnframes()))
        if sys.byteorder != "little":
            samples.byteswap()
    # Skip the transition while the compressor settles.
    levels = []
    for index in range(len(signals)):
        block = samples[round((index + .65)*rate):round((index + .95)*rate)]
        levels.append(20 * math.log10(math.sqrt(statistics.mean(x*x for x in block)) / 32768))
    return levels, 20 * math.log10(max(map(abs, samples)) / 32768)


def embedded_sample(jpeg):
    """A short MJPEG Matroska with a UTF-8 caption, no muxer dependency."""
    def elem(tag, data):
        length = len(data)
        width = (length + 1).bit_length() // 7 + 1
        return bytes.fromhex(tag) + (length | (1 << (7*width))).to_bytes(width, "big") + data

    def track(number, kind, codec, extra=b""):
        return elem("ae", elem("d7", bytes([number])) + elem("73c5", bytes([number])) +
                    elem("83", bytes([kind])) + elem("86", codec) + extra)

    header = elem("1a45dfa3", elem("4282", b"matroska"))
    info = elem("1549a966", elem("2ad7b1", b"\x0f\x42\x40") + elem("4489", struct.pack(">d", 5000.0)))
    size = elem("e0", elem("b0", b"\x02\x80") + elem("ba", b"\x01\x68"))
    tracks = elem("1654ae6b", track(1, 1, b"V_MJPEG", size) + track(2, 17, b"S_TEXT/UTF8"))
    sub = elem("a0", elem("a1", b"\x82\0\0\0Embedded text") + elem("9b", b"\x13\x88"))
    frames = b"".join(elem("a3", struct.pack(">BhB", 129, t, 128) + jpeg) for t in range(0, 5000, 500))
    return header + elem("18538067", info + tracks + elem("1f43b675", elem("e7", b"\0") + sub + frames))
