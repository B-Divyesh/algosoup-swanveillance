"""Local narration for the Austin cut. No hosted voice or customer data."""

from pathlib import Path

import numpy as np
from kokoro_onnx import Kokoro
from scipy.io.wavfile import write
from scipy.signal import resample_poly

LINES = [
    (0.12, "Two cars collide."),
    (1.74, "Who caught it on camera?"),
    (4.03, "Your law firm needs that video before it's erased."),
    (8.06, "In Swan Veillance, drop a pin at the crash site."),
    (12.02, "We searched a hundred meters around this spot in Austin."),
    (16.05, "Forty-five businesses. All with mailing addresses."),
    (20.02, "Check street photos for cameras facing the road."),
    (24.05, "The city lists eight traffic cameras nearby."),
    (28.01, "Here's the closest one, linked to the city's public feed."),
    (32.11, "Now replay one possible crash."),
    (34.68, "We want two angles."),
    (36.00, "Who saw the approach?"),
    (38.00, "And who saw the impact?"),
    (40.08, "First, ask the corner shop for street-facing video."),
    (43.04, "Then check if the city kept a recording."),
    (46.03, "Export the contacts. Ask them to save the footage."),
    (50.11, "Swan Veillance."),
]


def clock(t):
    return f"00:00:{int(t):02},{int(t % 1 * 1000):03}"


def main():
    k = Kokoro("kokoro-v1.0.onnx", "voices-v1.0.bin")
    voice = 0.65 * k.get_voice_style("am_michael") + 0.35 * k.get_voice_style("am_fenrir")
    rate = 48000
    track = np.zeros(56 * rate, np.float32)
    subs = []
    for i, (t, line) in enumerate(LINES):
        limit = LINES[i + 1][0] - t - 0.17 if i + 1 < len(LINES) else 1.7
        speed = 1.00 if i % 3 else 0.96
        for _ in range(3):
            x, sr = k.create(line, voice=voice, speed=speed, lang="en-us")
            indices = np.nonzero(abs(x) > 0.004)[0]
            x = x[max(0, indices[0] - 500) : indices[-1] + 1400]
            if len(x) / sr <= limit:
                break
            speed *= len(x) / sr / limit * 1.02
        duration = len(x) / sr
        print(line, round(duration, 2), round(speed, 2), flush=True)
        assert duration <= limit + 0.10
        x = resample_poly(x, rate, sr)
        j = round(t * rate)
        track[j : j + len(x)] = x * (0.13 / np.std(x))
        text = line.replace("Swan Veillance", "Swanveillance")
        subs.append(f"{i + 1}\n{clock(t)} --> {clock(t + duration + 0.09)}\n{text}\n")
    write("voice.wav", rate, track)
    Path("Swanveillance.srt").write_text("\n".join(subs))


if __name__ == "__main__":
    main()
