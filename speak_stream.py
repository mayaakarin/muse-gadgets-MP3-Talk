#!/usr/bin/env python3
"""Append Muse TTS stream output to an MP3 file as chunks arrive.

The MP3 file is created before synthesis starts. A JSON sidecar next to it
(`<output>.json`) is atomically replaced on every chunk so a reader can tell
streaming / done / error apart without guessing from the file size alone.
"""

from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
import time
from pathlib import Path


def write_status(path: Path, status: dict) -> None:
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(json.dumps(status, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    os.replace(tmp, path)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    text_group = parser.add_mutually_exclusive_group(required=True)
    text_group.add_argument("--text", help="text to speak")
    text_group.add_argument("--text-stdin", action="store_true", help="read text from stdin")
    parser.add_argument("--output", required=True, type=Path, help="MP3 file to append to")
    parser.add_argument("--voice", default="default", help="voice ID, or default")
    parser.add_argument("--language", default="ja", help="language code (default: ja)")
    parser.add_argument("--force", action="store_true", help="replace an existing output file")
    args = parser.parse_args()

    text = sys.stdin.read() if args.text_stdin else args.text
    text = text.strip()
    if not text:
        parser.error("text is empty")

    output: Path = args.output
    status_path = output.with_name(output.name + ".json")
    if output.exists() and not args.force:
        print(f"refusing to replace existing file: {output}", file=sys.stderr)
        return 2

    output.parent.mkdir(parents=True, exist_ok=True)
    started = time.perf_counter()
    status = {
        "version": 1,
        "state": "streaming",
        "text": text,
        "chars": len(text),
        "language": args.language,
        "bytes_written": 0,
        "final_bytes": None,
        "first_byte_ms": None,
        "elapsed_ms": 0,
        "error": None,
    }

    # Create/truncate first: a reader may start polling before synthesis
    # produces its first MP3 frame.
    with output.open("wb") as mp3:
        write_status(status_path, status)
        proc = subprocess.Popen(
            [
                "/opt/hatch/bin/tts",
                "speak",
                "--voice",
                args.voice,
                "--language",
                args.language,
                "--stream",
                "--text-stdin",
            ],
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
        )
        assert proc.stdin is not None and proc.stdout is not None and proc.stderr is not None
        proc.stdin.write(text.encode("utf-8"))
        proc.stdin.close()

        while True:
            chunk = os.read(proc.stdout.fileno(), 65536)
            if not chunk:
                break
            now_ms = round((time.perf_counter() - started) * 1000)
            if status["first_byte_ms"] is None:
                status["first_byte_ms"] = now_ms
            mp3.write(chunk)
            mp3.flush()
            status["bytes_written"] += len(chunk)
            status["elapsed_ms"] = now_ms
            write_status(status_path, status)

        stderr = proc.stderr.read().decode("utf-8", errors="replace").strip()
        return_code = proc.wait()

    status["elapsed_ms"] = round((time.perf_counter() - started) * 1000)
    if return_code == 0 and status["bytes_written"] > 0:
        status["state"] = "done"
        status["final_bytes"] = status["bytes_written"]
    else:
        status["state"] = "error"
        status["error"] = stderr or f"tts exited with status {return_code}"
    write_status(status_path, status)
    print(json.dumps(status, ensure_ascii=False))
    return 0 if status["state"] == "done" else 1


if __name__ == "__main__":
    raise SystemExit(main())
