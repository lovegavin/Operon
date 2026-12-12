"""Record the desktop for trial evidence: JPEG frames + an animated GIF.

No external encoder is required (the Windows trial host has no ffmpeg): frames
are captured with Pillow's ``ImageGrab`` at a fixed cadence and the GIF is the
review copy. The manifest records the cadence, frame count and SHA-256 values so
the recording can be cited as evidence.

Usage::

    python scripts/record_screen.py --out docs/audit/0.0.0/e2e-evidence/run-1/screen
    python scripts/record_screen.py --out DIR --seconds 300      # bounded capture
    python scripts/record_screen.py --out DIR --stop-file DIR/stop  # stop on flag
"""
from __future__ import annotations

import argparse
import hashlib
import json
import time
from datetime import datetime, timezone
from pathlib import Path

from PIL import Image, ImageGrab


def _sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", required=True, help="evidence directory")
    parser.add_argument("--seconds", type=float, default=0, help="0 means run until interrupted or stop file")
    parser.add_argument("--fps", type=float, default=1.0)
    parser.add_argument("--width", type=int, default=960, help="down-scale width for the GIF")
    parser.add_argument("--stop-file", default=None)
    args = parser.parse_args(argv)

    out = Path(args.out)
    frames_dir = out / "frames"
    frames_dir.mkdir(parents=True, exist_ok=True)
    started = datetime.now(timezone.utc).isoformat()
    start = time.time()
    frame = 0
    paths: list[Path] = []
    while True:
        if args.seconds and time.time() - start >= args.seconds:
            break
        if args.stop_file and Path(args.stop_file).exists():
            break
        image = ImageGrab.grab(all_screens=True)
        width, height = image.size
        scale = min(1.0, args.width / width)
        if scale < 1.0:
            image = image.resize((max(1, int(width * scale)), max(1, int(height * scale))))
        path = frames_dir / f"{frame:05d}.jpg"
        image.convert("RGB").save(path, quality=70)
        paths.append(path)
        frame += 1
        delay = frame / args.fps - (time.time() - start)
        if delay > 0:
            time.sleep(delay)

    if not paths:
        raise SystemExit("no frames captured (is a desktop session available?)")
    gif = out / "recording.gif"
    images = [Image.open(path).convert("P", palette=Image.ADAPTIVE) for path in paths]
    images[0].save(
        gif,
        save_all=True,
        append_images=images[1:],
        duration=int(1000 / args.fps),
        loop=0,
        optimize=True,
    )
    manifest = {
        "schema": "screen-recording/1",
        "started_at": started,
        "duration_seconds": round(time.time() - start, 3),
        "target_fps": args.fps,
        "frames": frame,
        "frames_dir": str(frames_dir),
        "gif": str(gif),
        "gif_bytes": gif.stat().st_size,
        "gif_sha256": _sha256(gif),
        "frames_sha256": {path.name: _sha256(path) for path in paths},
    }
    (out / "recording.json").write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({key: manifest[key] for key in ("duration_seconds", "frames", "gif", "gif_sha256")}))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
