"""Create a fresh video folder without modifying an existing project."""
import argparse
from pathlib import Path

from safety import atomic_copy, ensure_dir, safe_root

KIT = Path(__file__).resolve().parent


def create_video(folder):
    video = safe_root(folder)
    # A typo must not merge generated files with an unrelated project.
    video.mkdir(parents=True, exist_ok=False)
    for relative in ("audio", "assets/screens", "assets/broll", "assets/gifs", "assets/logos", "renders", "project"):
        ensure_dir(video, relative)
    atomic_copy(KIT, KIT / "shots_template.py", video, video / "shots.py")
    for name in ("package.json", "package-lock.json", "hyperframes.json"):
        atomic_copy(KIT, KIT / "project_template" / name, video, video / "project" / name)
    return video


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("video", help="new local video folder (must not already exist)")
    args = parser.parse_args(argv)
    try:
        video = create_video(args.video)
    except (ValueError, OSError) as exc:
        parser.exit(2, f"Cannot create video: {exc}\n")
    print(f"""ready: {video}
next:
  1. put your voiceover in {video / 'audio' / 'voice.mp3'}
  2. transcribe and tighten it with tools/transcribe.py and tools/tighten.py
  3. fill and review {video / 'shots.py'} (it is executable Python)
  4. install the generated project's locked dependencies with npm ci --ignore-scripts
  5. build with: python tools/edit_kit/build.py <video folder> --trust-shots
  6. run: python tools/edit_kit/storyboard.py <video folder>""")


if __name__ == "__main__":
    main()
