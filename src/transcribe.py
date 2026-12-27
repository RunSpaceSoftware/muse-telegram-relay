#!/usr/bin/env python3
"""Transcribe a Telegram voice/audio file locally with faster-whisper.

Run with the dedicated venv:
  <venv>/bin/python transcribe.py <audio-file> [--language <iso-code>]

Prints JSON: {"text": ..., "language": ..., "language_probability": ...,
"duration": ...}. The small multilingual model (int8, CPU) is cached under
~/workspace/models. No network is used once the model is downloaded.
"""
import argparse
import json
import os
import subprocess
import sys
import tempfile
import wave

MODEL_ROOT = os.environ.get("WHISPER_MODEL_ROOT") or os.path.expanduser("~/workspace/models")


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("audio")
    parser.add_argument("--language", help="ISO code; omit for auto-detection")
    parser.add_argument("--model", default="small")
    args = parser.parse_args()

    if not os.path.isfile(args.audio):
        print(json.dumps({"ok": False, "error": f"file not found: {args.audio}"}))
        return 1

    import numpy as np
    from faster_whisper import WhisperModel

    # Decode with ffmpeg to 16 kHz mono WAV and hand faster-whisper a numpy
    # array; this avoids its PyAV decoder, whose API varies by version.
    with tempfile.NamedTemporaryFile(suffix=".wav", delete=False) as tmp:
        wav_path = tmp.name
    try:
        subprocess.run(
            ["ffmpeg", "-y", "-v", "error", "-i", args.audio,
             "-ar", "16000", "-ac", "1", "-c:a", "pcm_s16le", wav_path],
            check=True, capture_output=True, text=True,
        )
        with wave.open(wav_path, "rb") as wav:
            frames = wav.readframes(wav.getnframes())
        audio = np.frombuffer(frames, dtype=np.int16).astype(np.float32) / 32768.0
    except subprocess.CalledProcessError as exc:
        print(json.dumps({"ok": False, "error": f"ffmpeg decode failed: {exc.stderr[-300:]}"}))
        return 1
    finally:
        if os.path.exists(wav_path):
            os.unlink(wav_path)

    model = WhisperModel(args.model, device="cpu", compute_type="int8",
                         download_root=MODEL_ROOT)
    segments, info = model.transcribe(
        audio,
        language=args.language,
        vad_filter=True,
        beam_size=5,
    )
    text = " ".join(seg.text.strip() for seg in segments).strip()
    print(json.dumps({
        "ok": True,
        "text": text,
        "language": info.language,
        "language_probability": round(info.language_probability, 3),
        "duration": round(info.duration, 2),
    }, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
