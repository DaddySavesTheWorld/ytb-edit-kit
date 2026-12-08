"""Convert local GIF/WebP to video: gif2mp4.py input.gif output.mp4 seconds [once]."""
import argparse
import json
from pathlib import Path
import subprocess
import tempfile

from media_safety import check_output, finite_number, local_file, output_file
from edit_kit.safety import safe_path
from edit_kit.theme import validate_color


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source")
    parser.add_argument("output")
    parser.add_argument("seconds", type=float)
    parser.add_argument("mode", choices=["once"], nargs="?")
    parser.add_argument("--overwrite", action="store_true")
    args = parser.parse_args(argv)
    seconds = finite_number(args.seconds, "Duration", minimum=0.02, maximum=600)
    source = local_file(args.source)
    dest = check_output(args.output, args.overwrite)
    if source == dest:
        raise ValueError("Output must not replace the source image")
    if dest.suffix.lower() not in {".mp4", ".webm"}:
        raise ValueError("Output must have an .mp4 or .webm extension")
    design = safe_path(Path(__file__).resolve().parent.parent, "brand", "design.json")
    settings = json.loads(design.read_text(encoding="utf8")) if design.exists() else {}
    if not isinstance(settings, dict):
        raise ValueError("Brand settings must be a JSON object")
    color = validate_color(settings.get("background", "#111214")).lstrip("#")
    if len(color) == 3:
        color = "".join(c * 2 for c in color)
    background = tuple(int(color[i:i + 2], 16) for i in (0, 2, 4)) + (255,)
    from PIL import Image
    alpha = dest.suffix.lower() == ".webm"
    with Image.open(source) as image, tempfile.TemporaryDirectory(prefix="edit-kit-gif-") as directory:
        if image.format not in {"GIF", "WEBP"}:
            raise ValueError("Input must decode as GIF or WebP")
        count = getattr(image, "n_frames", 1)
        if count > 10000:
            raise ValueError("Image has too many frames (maximum 10000)")
        # Cache each source frame once instead of retaining every decoded image in RAM.
        durations = []
        for index in range(count):
            image.seek(index)
            frame = image.convert("RGBA")
            if not alpha:
                bg = Image.new("RGBA", frame.size, background)
                bg.alpha_composite(frame)
                frame = bg.convert("RGB")
            frame.save(Path(directory) / f"f{index:05d}.png")
            duration = finite_number(image.info.get("duration", 100), "GIF frame duration", maximum=600000)
            durations.append(max(20, duration) / 1000)
        listing, elapsed, index = [], 0.0, 0
        while elapsed < seconds:
            frame_index = min(index, count - 1) if args.mode == "once" else index % count
            filename = f"f{frame_index:05d}.png"
            duration = seconds - elapsed if args.mode == "once" and index >= count - 1 else min(durations[frame_index], seconds - elapsed)
            listing.append(f"file '{filename}'\nduration {duration}")
            elapsed += duration
            index += 1
        listing.append(f"file '{filename}'")
        manifest = Path(directory) / "frames.txt"
        manifest.write_text("\n".join(listing), encoding="ascii")
        with output_file(dest, args.overwrite) as temp:
            subprocess.run(["ffmpeg", "-nostdin", "-v", "error", "-y", "-protocol_whitelist", "file,pipe",
                            "-f", "concat", "-safe", "1", "-i", str(manifest),
                            "-vf", f"scale='min(1280,iw*3)':-2:flags=lanczos,fps=30,format={'yuva420p' if alpha else 'yuv420p'}",
                            "-t", str(seconds)] +
                           (["-c:v", "libvpx-vp9", "-b:v", "3M", "-auto-alt-ref", "0"] if alpha else
                            ["-c:v", "libx264", "-crf", "18"]) + [str(temp)], check=True)
    print("ok", dest, count, "frames")


if __name__ == "__main__":
    main()
