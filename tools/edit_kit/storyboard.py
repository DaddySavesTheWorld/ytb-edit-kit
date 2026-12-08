"""Snapshot a built, reviewed project into a new storyboard run directory."""
import argparse
import json
import math
from pathlib import Path
import subprocess
import tempfile

from hyperframes import run_hyperframes
from safety import ensure_dir, safe_path, safe_root


def load_shots(path):
    shots = json.loads(path.read_text(encoding="utf8"))
    if not isinstance(shots, list) or not 1 <= len(shots) <= 400:
        raise ValueError("shot_times.json must contain 1–400 shots; storyboard longer videos in sections")
    previous = -1.0
    for shot in shots:
        if not isinstance(shot, dict):
            raise ValueError("each shot must be an object")
        for name in ("t", "e"):
            value = shot.get(name)
            if type(value) not in (int, float) or not math.isfinite(value) or value < 0:
                raise ValueError("shot times must be finite, nonnegative numbers")
        if shot["e"] <= shot["t"] or shot["t"] <= previous:
            raise ValueError("shots must have positive durations and increasing start times")
        previous = shot["t"]
        if type(shot.get("k")) is not int or shot["k"] < 0:
            raise ValueError("shot numbers must be nonnegative integers")
        for name in ("kind", "at"):
            value = shot.get(name)
            if not isinstance(value, str) or len(value) > 10000 or any(ord(c) < 32 for c in value):
                raise ValueError("shot labels must be plain single-line text")
    return shots


def make_storyboard(folder):
    from PIL import Image, ImageDraw, ImageFont

    video = safe_root(folder)
    project = safe_path(video, "project")
    if not safe_path(project, "index.html").is_file():
        raise ValueError("build and review the project before making a storyboard")
    shots = load_shots(safe_path(video, "shot_times.json"))
    ats = [round(min(s["t"] + 1.0, (s["t"] + s["e"]) / 2), 3) for s in shots]
    parent = ensure_dir(video, "storyboard")
    # Never remove old storyboard files. The exact run path is printed below.
    out = Path(tempfile.mkdtemp(prefix="run-", dir=parent))
    frames_dir = safe_path(out, "frames")
    run_hyperframes(project, ["snapshot", str(project), "--at", ",".join(map(str, ats)),
                             "--no-end", "-o", str(frames_dir)], check=True)
    safe_path(out, "frames")
    frames = sorted(frames_dir.glob("*.png"))
    if len(frames) != len(shots):
        raise ValueError(f"expected {len(shots)} frames, got {len(frames)}; incomplete run retained at {out}")
    width, height, cols = 480, 270, 4
    rows = (len(frames) + cols - 1) // cols
    sheet = Image.new("RGB", (cols * (width + 16) + 16, rows * (height + 70) + 16), (24, 24, 24))
    try:
        font = ImageFont.truetype("DejaVuSans.ttf", 18)
    except OSError:
        font = ImageFont.load_default()
    draw = ImageDraw.Draw(sheet)
    for q, (frame, shot) in enumerate(zip(frames, shots)):
        frame = safe_path(out, frame)
        x, y = 16 + q % cols * (width + 16), 16 + q // cols * (height + 70)
        with Image.open(frame) as im:
            sheet.paste(im.convert("RGB").resize((width, height)), (x, y))
        draw.text((x, y + height + 6), f"{shot['k']}  {shot['kind']}  {shot['t']:.1f}s", fill=(255, 210, 0), font=font)
        draw.text((x, y + height + 30), ('"' + shot["at"] + '"')[:52], fill=(220, 220, 220), font=font)
    output = safe_path(out, "storyboard.jpg")
    with output.open("xb") as stream:
        sheet.save(stream, format="JPEG", quality=88)
    return output, len(frames)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("video", help="local video folder containing a reviewed build")
    args = parser.parse_args(argv)
    try:
        path, count = make_storyboard(args.video)
    except (ValueError, OSError, subprocess.CalledProcessError) as exc:
        parser.exit(2, f"Cannot make storyboard: {exc}\n")
    print(f"storyboard: {path} ({count} shots)")


if __name__ == "__main__":
    main()
