"""Beat edit and original stereo foley; mux with the rendered clips."""

import subprocess as sp
import sys
import numpy as np
from scipy.signal import butter, sosfilt
from scipy.io.wavfile import read, write
from scipy.ndimage import maximum_filter1d, uniform_filter1d

RATE = 48000
rng = np.random.default_rng(1347875)
track = np.frombuffer(
    sp.check_output(
        [
            "ffmpeg",
            "-v",
            "error",
            "-i",
            "rock.mp3",
            "-ar",
            str(RATE),
            "-ac",
            "2",
            "-f",
            "f32le",
            "-",
        ]
    ),
    dtype="<f4",
).reshape(-1, 2)
sr, voice = read("voice.wav")
assert sr == RATE
bed = np.zeros((len(voice), 2), dtype=np.float32)
bed[: len(track)] = track
bed[32 * RATE : 34 * RATE] *= np.linspace(0.14, 0.94, 2 * RATE)[:, None]
mid = bed.mean(axis=1)
bed -= 0.34 * sosfilt(butter(2, [350, 4600], fs=RATE, btype="bandpass", output="sos"), mid)[:, None]
duck = maximum_filter1d(np.abs(voice) > 0.04, int(RATE * 0.42))
gain = uniform_filter1d(duck.astype(float), int(RATE * 0.34))
bed *= (0.76 - 0.44 * gain)[:, None]
fx = np.zeros_like(bed)


def layer(start, signal, pan=0):
    i = round(start * RATE)
    pan = np.asarray(pan)
    fx[i : i + len(signal)] += np.column_stack(
        (signal * np.sqrt(1 - pan), signal * np.sqrt(1 + pan))
    )


def tap(start, frequency=980, level=0.11, pan=0):
    t = np.arange(int(0.19 * RATE)) / RATE
    signal = np.sin(2 * np.pi * t * frequency) * np.exp(-29 * t)
    signal += rng.normal(size=len(t)) * np.exp(-320 * t) * 0.6
    layer(start, level * signal * (1 - np.exp(-1900 * t)), pan)


def air(beat, duration, level, reverse=False):
    t = np.arange(round(RATE * duration)) / RATE / duration
    n = rng.normal(size=len(t))
    soft = sosfilt(butter(2, [210, 1800], fs=RATE, btype="bandpass", output="sos"), n)
    bright = sosfilt(butter(2, [1600, 7000], fs=RATE, btype="bandpass", output="sos"), n)
    env = np.sin(np.pi * t) ** 3
    layer(
        beat - duration * 0.5,
        level * env * (soft + bright * env * 0.32),
        (0.5 - t) * (-1.7 if reverse else 1.7),
    )


for i, beat in enumerate((1, 4, 8, 12, 16, 20, 24, 28, 32, 34.5, 38.02, 40, 46, 50)):
    air(beat, 0.68, 0.19 if beat in (4, 16, 32, 40) else 0.11, i % 2)
    t = np.arange(RATE) / RATE
    layer(beat, 0.17 * np.sin(2 * np.pi * (47 * t + 2.2 * (1 - np.exp(-38 * t)))) * np.exp(-6 * t))
for beat, gain in ((1, 0.38), (34.5, 0.16), (38.02, 0.12)):
    clang = sosfilt(
        butter(2, [80, 5100], fs=RATE, btype="bandpass", output="sos"), rng.normal(size=RATE)
    )
    layer(beat, gain * clang * (np.exp(-17 * t) + 0.18 * np.exp(-4 * t)))
    layer(beat, gain * np.sin(2 * np.pi * (56 * t + 2 * (1 - np.exp(-70 * t)))) * np.exp(-9 * t))
layer(35.22, np.sin(2 * np.pi * (60 * t + 460 * t**2)) * np.sin(np.pi * t) ** 5 * 0.049, 0.34)
for i in range(17):
    tap(8.55 + i * 1.11 / 17, 650 + rng.random() * 440, 0.087, (i - 9) / 14)
for i in range(5):
    tap(16.1 + i * 0.115, 650 * 2 ** (i / 12), 0.078, 0.45)
for beat in (10.95, 12.25, 17, 28.52, 29.8, 36, 38, 40.26, 43, 46.56, 47.02):
    tap(beat, 945, 0.12)
for beat in (20.36, 21.9, 23.1):
    air(beat, 0.46, 0.21, True)
for beat in (24.3, 25.3, 26.3):
    tap(beat, 1318, 0.1, -0.45)
for delay in (0.08, 0.16, 0.24):
    i = round(delay * RATE)
    bed[i:] += fx[:-i, ::-1] * 0.17 * np.exp(-6 * delay)
mix = bed + fx + (np.tanh(voice * 2.9) * 0.46)[:, None]
mix = np.tanh(mix * 1.42)
write("mix.wav", RATE, (mix * (23100 / np.max(np.abs(mix)))).astype("<i2"))
if "--audio-only" in sys.argv:
    sys.exit()
sp.run(
    [
        "ffmpeg",
        "-y",
        "-v",
        "error",
        "-f",
        "concat",
        "-safe",
        "0",
        "-i",
        "parts.txt",
        "-i",
        "mix.wav",
        "-i",
        "Swanveillance.srt",
        "-map",
        "0:v",
        "-map",
        "1:a",
        "-map",
        "2:s",
        "-c:s",
        "mov_text",
        "-metadata:s:s:0",
        "language=eng",
        "-c:v",
        "copy",
        "-c:a",
        "aac",
        "-b:a",
        "256k",
        "-movflags",
        "+faststart",
        "-metadata",
        "title=Swanveillance | Find the footage",
        "-metadata",
        "comment=Concept film. Iron Bacon by Kevin MacLeod (incompetech.com), mixed, CC BY 4.0. Mapillary photos by mly_aus04, cropped and graded, CC BY-SA 4.0. Synthetic narration.",
        "Swanveillance-Replay.mp4",
    ],
    check=True,
)
