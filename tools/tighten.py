"""Shorten pauses in the current audio folder's voice.mp3 using words.json.

Writes voice_tight.wav, words_tight.json, cuts.json and tighten_filter.txt.
Use --output-dir to keep another revision, or --overwrite to replace outputs.
"""
import argparse
import difflib
import json
from pathlib import Path
import re
import subprocess
import tempfile

from media_safety import check_output, finite_number, load_words, local_file, media_input, output_file, write_text
from edit_kit.safety import safe_path, safe_root

MAXGAP, KEEP = .30, .22
HOLDS = {}  # Optional reviewed code setting: {word_time_seconds: extra_hold_seconds}.


def norm(word):
    return re.sub(r"[^a-z0-9']", "", word.lower())


def cadence_beats(data, path="voiceover_cadence.txt"):
    path = safe_path(Path.cwd(), path)
    if not path.exists():
        return []
    said = [w for segment in data for w in segment["words"]]
    script, marks = [], []
    for index, chunk in enumerate(re.split(r'<break time="([\d.]+)s"\s*/>', local_file(path).read_text(encoding="utf8"))):
        if index % 2:
            marks.append((len(script) - 1, finite_number(float(chunk), "Cadence pause", maximum=600)))
        else:
            script += [word for word in map(norm, chunk.split()) if word]
    blocks = difflib.SequenceMatcher(None, script, [norm(w["w"]) for w in said], autojunk=False).get_matching_blocks()
    beats = []
    for at, amount in marks:
        hits = [block for block in blocks if block.size and block.a <= at]
        if hits:
            block = hits[-1]
            beats.append((said[block.b + min(at - block.a, block.size - 1)]["e"], amount))
    print(f"{len(beats)} cadence beats ({len(marks)} in script)")
    return beats


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output-dir", default=".")
    parser.add_argument("--overwrite", action="store_true")
    args = parser.parse_args(argv)
    input_args = media_input("voice.mp3")
    data = load_words("words.json")
    outdir = safe_root(args.output_dir)
    outputs = {name: check_output(safe_path(outdir, name), args.overwrite) for name in
               ("voice_tight.wav", "words_tight.json", "cuts.json", "tighten_filter.txt")}
    beats = cadence_beats(data)
    for at, amount in HOLDS.items():
        finite_number(at, "Hold time")
        finite_number(amount, "Hold duration", maximum=600)
    log = subprocess.run(["ffmpeg", "-nostdin", "-hide_banner", *input_args, "-af",
                          f"silencedetect=n=-34dB:d={MAXGAP}", "-f", "null", "-"],
                         capture_output=True, text=True, check=True).stderr
    starts = [float(x) for x in re.findall(r"silence_start: ([\d.]+)", log)]
    ends = [float(x) for x in re.findall(r"silence_end: ([\d.]+)", log)]
    duration = finite_number(float(subprocess.run(
        ["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", *input_args],
        capture_output=True, text=True, check=True).stdout), "Audio duration", minimum=.001)
    segments, current = [], 0.0
    for start, end in zip(starts, ends):
        if start < .05:
            current = max(0, end - .05)
            continue
        if end >= duration - .01:
            segments.append((current, min(duration, start + .25)))
            current = None
            break
        keep = next((min(amount, end - start) for at, amount in beats if start - .3 <= at <= end), KEEP)
        segments.append((current, start + keep / 2))
        current = end - keep / 2
    if current is not None:
        segments.append((current, duration))
    segments = [(a, b) for a, b in segments if b > a]
    if not segments:
        raise ValueError("No audio remains after pause detection")
    pieces, elapsed, mapping = [], 0.0, []
    for start, end in segments:
        mapping.append((start, end, elapsed))
        pieces.append(("a", start, end))
        elapsed += end - start
        for at, amount in HOLDS.items():
            if start < at <= end + .3 and not any(p[0] == "s" and p[3] == at for p in pieces):
                pieces.append(("s", amount, 0, at))
                elapsed += amount

    def remap(value):
        for start, end, new in mapping:
            if start - .15 <= value <= end + .15:
                return round(new + min(max(value - start, 0), end - start), 3)
        start, end, new = min(mapping, key=lambda item: min(abs(value - item[0]), abs(value - item[1])))
        return round(new if value < start else new + end - start, 3)

    filters, labels = [], []
    for index, piece in enumerate(pieces):
        if piece[0] == "a":
            filters.append(f"[0:a]atrim={piece[1]:.3f}:{piece[2]:.3f},asetpts=PTS-STARTPTS,afade=t=in:d=0.012,afade=t=out:st={max(0, piece[2] - piece[1] - .012):.3f}:d=0.012[p{index}]")
        else:
            filters.append(f"anullsrc=r=44100:cl=stereo,atrim=0:{piece[1]}[p{index}]")
        labels.append(f"[p{index}]")
    filters.append("".join(labels) + f"concat=n={len(pieces)}:v=0:a=1,loudnorm=I=-14:TP=-1.5:LRA=9,aresample=48000[o]")
    filter_text = ";\n".join(filters)
    with tempfile.TemporaryDirectory(prefix="edit-kit-tighten-") as directory:
        filter_path = Path(directory) / "filter.txt"
        filter_path.write_text(filter_text, encoding="ascii")
        with output_file(outputs["voice_tight.wav"], args.overwrite) as temp:
            subprocess.run(["ffmpeg", "-nostdin", "-v", "error", "-y", *input_args,
                            "-filter_complex_script", str(filter_path), "-map", "[o]", "-ar", "48000", str(temp)], check=True)
    for segment in data:
        for word in segment["words"]:
            word["s"], word["e"] = remap(word["s"]), remap(word["e"])
        segment["start"], segment["end"] = segment["words"][0]["s"], segment["words"][-1]["e"]
    write_text(outputs["words_tight.json"], json.dumps(data, indent=1), args.overwrite)
    write_text(outputs["cuts.json"], json.dumps({"segments_kept": segments, "holds": HOLDS, "map": mapping}, indent=1), args.overwrite)
    write_text(outputs["tighten_filter.txt"], filter_text, args.overwrite)
    print(f"orig {duration:.1f}s -> new {elapsed:.1f}s, {len(segments) - 1} pauses shortened -> {outdir}")


if __name__ == "__main__":
    main()
