"""Compare a local render's spoken words with its project's voice transcript."""
import argparse
import difflib
from pathlib import Path
import re
import subprocess
import sys

# Use the kit's own modules, never a project directory on the import path.
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from media_safety import load_words, media_input
from edit_kit.safety import safe_path, safe_root


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("video")
    parser.add_argument("render")
    args = parser.parse_args(argv)
    video = safe_root(args.video)
    tight = safe_path(video, "audio", "words_tight.json")
    words_file = tight if tight.exists() else safe_path(video, "audio", "words.json")
    norm = lambda word: re.sub(r"[^a-z0-9]", "", word.lower())
    want = [norm(w["w"]) for segment in load_words(words_file) for w in segment["words"]]
    input_args = media_input(args.render)
    import numpy as np
    from faster_whisper import WhisperModel
    pcm = np.frombuffer(subprocess.run(["ffmpeg", "-nostdin", "-v", "error", *input_args,
                                       "-ac", "1", "-ar", "16000", "-f", "f32le", "-"],
                                      capture_output=True, check=True).stdout, np.float32)
    segments, _ = WhisperModel("small.en", device="cpu", compute_type="int8").transcribe(pcm, word_timestamps=True, beam_size=5)
    got, times = [], []
    for segment in segments:
        for word in segment.words:
            got.append(norm(word.word))
            times.append(word.start)
    comparison = difflib.SequenceMatcher(None, want, got, autojunk=False)
    lost = []
    for operation, a, b, c, _ in comparison.get_opcodes():
        if operation in ("delete", "replace"):
            lost.append((" ".join(want[a:b]), times[min(c, len(times) - 1)] if times else 0))
    print(f"words in the voice: {len(want)}, heard in the render: {len(got)}, match {comparison.ratio() * 100:.1f}%")
    for text, at in lost[:40]:
        print(f"  {int(at // 60)}:{at % 60:05.2f}  missing or changed: {text}")
    if not lost:
        print("  every word is clear")
    loudness = subprocess.run(["ffmpeg", "-nostdin", "-hide_banner", *input_args, "-af", "ebur128=peak=true", "-f", "null", "-"],
                              capture_output=True, text=True, check=True).stderr
    integrated = re.findall(r"I:\s+(-?[\d.]+) LUFS", loudness)
    peak = re.findall(r"Peak:\s+(-?[\d.]+) dBFS", loudness)
    if integrated:
        print(f"loudness {integrated[-1]} LUFS (YouTube target about -14), true peak {peak[-1] if peak else '?'} dBFS")
    print("Whisper mishears some words on its own: check each listed spot by ear before changing the edit.")


if __name__ == "__main__":
    main()
