"""Word-level transcript: transcribe.py voice.mp3 [script.txt] [--output words.json]."""
import argparse
import json
import subprocess

from media_safety import check_output, local_file, media_input, write_text


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("audio")
    parser.add_argument("script", nargs="?")
    parser.add_argument("--output", default="words.json")
    parser.add_argument("--overwrite", action="store_true")
    args = parser.parse_args(argv)
    input_args = media_input(args.audio)
    dest = check_output(args.output, args.overwrite)
    if dest == local_file(args.audio) or (args.script and dest == local_file(args.script)):
        raise ValueError("Transcript output must not replace an input")
    prompt = local_file(args.script).read_text(encoding="utf8")[:800] if args.script else None
    import numpy as np
    from faster_whisper import WhisperModel
    pcm = subprocess.run(["ffmpeg", "-nostdin", "-v", "error", *input_args,
                          "-ac", "1", "-ar", "16000", "-f", "f32le", "-"], capture_output=True, check=True).stdout
    src = np.frombuffer(pcm, np.float32)
    model = WhisperModel("small.en", device="cpu", compute_type="int8")
    segs, _ = model.transcribe(src, word_timestamps=True, initial_prompt=prompt, vad_filter=False, beam_size=5)
    out = []
    for segment in segs:
        words = [{"w": w.word.strip(), "s": round(w.start, 3), "e": round(w.end, 3)}
                 for w in segment.words if w.word.strip()]
        if words:
            out.append({"start": words[0]["s"], "end": words[-1]["e"], "text": segment.text.strip(), "words": words})
    write_text(dest, json.dumps(out, indent=1), args.overwrite)
    duration = len(src) / 16000.0
    print(len(out), "segments,", sum(len(s["words"]) for s in out), f"words ({duration:.1f}s audio) -> {dest}")
    for a, b in zip(out, out[1:]):
        gap = b["start"] - a["end"]
        if gap > 4.0:
            print(f"  ! warning: {gap:.1f}s gap ({a['end']:.1f}s -> {b['start']:.1f}s); check audio and re-transcribe a slice")
    if not out:
        print("  ! warning: 0 words transcribed")
    elif duration - out[-1]["end"] > 5.0:
        print(f"  ! warning: transcript ends at {out[-1]['end']:.1f}s but audio is {duration:.1f}s")


if __name__ == "__main__":
    main()
