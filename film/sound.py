"""Join the intro and closing chords of the supplied recording. No voiceover."""

import argparse
import subprocess as sp

import numpy as np
from scipy.io.wavfile import write

RATE = 48000


def mix(source):
    raw = sp.check_output(
        [
            "ffmpeg",
            "-v",
            "error",
            "-i",
            source,
            "-ar",
            str(RATE),
            "-ac",
            "2",
            "-f",
            "f32le",
            "-",
        ]
    )
    track = np.frombuffer(raw, dtype="<f4").reshape(-1, 2)
    if abs(len(track) / RATE - 292.93) > 0.15:
        raise ValueError("Cue points require the original 4:52.93 recording.")
    # The first full-band accent (29.44) hits the radar cut at 28.80.
    start = round(0.64 * RATE)
    hit = 54 * RATE
    bed = track[start : start + hit].copy()
    outro = track[round(284.44 * RATE) :]
    fade = round(0.065 * RATE)
    ramp = np.linspace(0, 1, fade)[:, None]
    bed[:fade] *= ramp
    bed[-fade:] *= 1 - ramp
    bed[-fade:] += track[round(284.44 * RATE) - fade : round(284.44 * RATE)] * ramp
    bed = np.concatenate((bed, outro))[: round(60.3 * RATE)]
    time = np.arange(len(bed)) / RATE
    gain = np.interp(
        time, [0, 12, 28.7, 44, 54, 59.8, 60.3], [1.6, 1.45, 1, 0.81, 0.76, 0.76, 0]
    )
    bed *= gain[:, None]
    write("music.wav", RATE, bed * (0.86 / np.max(np.abs(bed))))


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("source", help="Original, locally supplied audio file")
    parser.add_argument("--mix-only", action="store_true")
    args = parser.parse_args()
    mix(args.source)
    if not args.mix_only:
        sp.run(
            [
                "ffmpeg",
                "-y",
                "-v",
                "error",
                "-f",
                "concat",
                "-i",
                "parts.txt",
                "-i",
                "music.wav",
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
                "comment=Music: AC/DC, Thunderstruck (excerpt). Mapillary: mly_aus04, cropped and graded, CC BY-SA 4.0. Camera still: City of Austin.",
                "Swanveillance-Thunder.mp4",
            ],
            check=True,
        )
