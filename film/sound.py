"""Beat edit and original stereo foley; mux with the rendered clips."""

import subprocess as sp
import numpy as np
from scipy.signal import butter, sosfilt
from scipy.io.wavfile import write

RATE = 48000
rng = np.random.default_rng(1347875)
track = np.frombuffer(
    sp.check_output(
        [
            "ffmpeg",
            "-v",
            "error",
            "-i",
            "voltaic.mp3",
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
bed = track[8 * RATE : 54 * RATE].copy()
join = 32 * RATE
fade = int(0.02 * RATE)
bed[join - fade : join] *= np.linspace(1, 0, fade)[:, None]
bed[join - fade : join] += track[182 * RATE - fade : 182 * RATE] * np.linspace(0, 1, fade)[:, None]
bed[join:] = track[182 * RATE : 196 * RATE]
bed[:2400] *= np.linspace(0, 1, 2400)[:, None]
bed *= 0.6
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


for i, beat in enumerate((4, 8, 12, 16, 20, 24, 28, 32, 36, 40)):
    air(beat, 0.68, 0.19 if beat in (4, 16, 32, 40) else 0.11, i % 2)
    t = np.arange(RATE) / RATE
    layer(beat, 0.17 * np.sin(2 * np.pi * (47 * t + 2.2 * (1 - np.exp(-38 * t)))) * np.exp(-6 * t))
for beat in (0, 0.5, 1, 1.5, 2):
    tap(beat, 530, 0.15)
    air(beat + 0.07, 0.13, 0.22)
for i in range(17):
    tap(8.55 + i * 1.11 / 17, 650 + rng.random() * 440, 0.087, (i - 9) / 14)
for i in range(5):
    tap(16.1 + i * 0.115, 650 * 2 ** (i / 12), 0.078, 0.45)
    tap(36.12 + i * 0.28, 670 * 2 ** (i / 12), 0.08, 0.3)
for beat in (10.95, 12.25, 17, 24.49, 25.11, 25.73, 32.53, 33.03):
    tap(beat, 945, 0.12)
for beat in (20.36, 21.9, 23.1):
    air(beat, 0.46, 0.21, True)
for beat in (28.3, 29.3, 30.3):
    tap(beat, 1318, 0.1, -0.45)
for delay in (0.08, 0.16, 0.24):
    i = round(delay * RATE)
    bed[i:] += fx[:-i, ::-1] * 0.17 * np.exp(-6 * delay)
mix = bed + fx
write("mix.wav", RATE, (mix * (29400 / np.max(np.abs(mix)))).astype("<i2"))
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
        "-map",
        "0:v",
        "-map",
        "1:a",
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
        "comment=Concept film. Voltaic by Kevin MacLeod (incompetech.com), edited, CC BY 4.0. Mapillary photos by mly_aus04, cropped and graded, CC BY-SA 4.0.",
        "Swanveillance.mp4",
    ],
    check=True,
)
