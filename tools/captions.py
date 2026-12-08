"""Create SRT/ASS captions from word timings, using validated brand settings."""
import argparse
import html
import json
from pathlib import Path
import re

from media_safety import check_output, finite_number, load_words, local_file, write_text
from edit_kit.safety import safe_path
from edit_kit.theme import validate_color, validate_font_name


def plain_text(value):
    if any(ord(c) < 32 and c not in "\t\r\n" for c in value):
        raise ValueError("Caption text contains a control character")
    return " ".join(value.split())


def ass_text(value):
    text = plain_text(value)
    # ASS has control sequences in ordinary text and no portable literal brace
    # escaping across subtitle players. Fail closed rather than changing words.
    if re.search(r"[{}]|\\[Nnh]", text):
        raise ValueError("Caption text contains ASS control syntax; use --format srt for literal text")
    return text


def timestamp(seconds, srt):
    scale = 1000 if srt else 100
    total = round(seconds * scale)
    hours, rest = divmod(total, 3600 * scale)
    minutes, rest = divmod(rest, 60 * scale)
    secs, fraction = divmod(rest, scale)
    return (f"{hours:02d}:{minutes:02d}:{secs:02d},{fraction:03d}" if srt else
            f"{hours}:{minutes:02d}:{secs:02d}.{fraction:02d}")


def ass_color(value):
    color = validate_color(value).lstrip("#")
    if len(color) == 3:
        color = "".join(c * 2 for c in color)
    return f"&H00{color[4:6]}{color[2:4]}{color[0:2]}".upper()


def caption_settings(design):
    if not isinstance(design, dict):
        raise ValueError("Brand settings must be a JSON object")
    font = validate_font_name(design.get("font_body", "Arial"))
    size = design.get("caption_size", 56)
    if isinstance(size, bool) or not isinstance(size, int) or not 8 <= size <= 512:
        raise ValueError("caption_size must be an integer between 8 and 512")
    position = design.get("caption_position", "bottom")
    if position not in {"top", "bottom"}:
        raise ValueError("caption_position must be top or bottom")
    return font, size, position, ass_color(design.get("text", "#FFFFFF")), ass_color(design.get("accent", "#FFFFFF"))


def render_captions(words, design, max_chars=32, width=1920, height=1080, keys=(), formats=("srt", "ass")):
    font, size, position, text_color, accent_color = caption_settings(design)
    keys = {f"{finite_number(t, 'Key time'):.2f}" for t in keys}
    groups, current = [], []
    for word in words:
        word = dict(word, w=plain_text(word["w"]))
        gap = word["s"] - current[-1]["e"] if current else 0
        if current and (len(" ".join(w["w"] for w in current + [word])) > max_chars or gap >= .35):
            groups.append(current)
            current = []
        current.append(word)
        if word["w"].endswith((".", "?", "!")):
            groups.append(current)
            current = []
    if current:
        groups.append(current)
    srt, events = [], []
    for index, group in enumerate(groups):
        start = max(0.0, group[0]["s"] - .05)
        next_start = groups[index + 1][0]["s"] - .05 if index + 1 < len(groups) else group[-1]["e"] + .6
        end = max(start + .01, min(next_start, group[-1]["e"] + .6))
        line = html.escape(" ".join(w["w"] for w in group), quote=False)
        srt.append(f"{index + 1}\n{timestamp(start, True)} --> {timestamp(end, True)}\n{line}\n")
        if "ass" in formats:
            styled = " ".join(("{\\c" + accent_color + "&}" + ass_text(w["w"]) + "{\\c" + text_color + "&}")
                              if f"{w['s']:.2f}" in keys else ass_text(w["w"]) for w in group)
            events.append(f"Dialogue: 0,{timestamp(start, False)},{timestamp(end, False)},Cap,,0,0,0,,{styled}")
    margin = int(height * (.12 if position == "top" else .3))
    ass = f"""[Script Info]
ScriptType: v4.00+
PlayResX: {width}
PlayResY: {height}

[V4+ Styles]
Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding
Style: Cap,{font},{size},{text_color},{accent_color},&H00000000,&H80000000,-1,0,0,0,100,100,0,0,1,3,0,{8 if position == 'top' else 2},60,60,{margin},1

[Events]
Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text
""" + "\n".join(events) + "\n"
    return {"srt": "\n".join(srt), "ass": ass}, len(groups)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("words")
    parser.add_argument("output", help="Output prefix, without .srt/.ass")
    parser.add_argument("--max", dest="max_chars", type=int, default=32)
    parser.add_argument("--key", type=float, action="append", default=[])
    parser.add_argument("--size", default="1920x1080")
    parser.add_argument("--format", choices=["both", "srt", "ass"], default="both")
    parser.add_argument("--overwrite", action="store_true")
    args = parser.parse_args(argv)
    if not 1 <= args.max_chars <= 1000:
        raise ValueError("--max must be between 1 and 1000")
    if not re.fullmatch(r"[0-9]{1,5}x[0-9]{1,5}", args.size.lower()):
        raise ValueError("--size must be WIDTHxHEIGHT")
    width, height = map(int, args.size.lower().split("x"))
    if not (1 <= width <= 16384 and 1 <= height <= 16384):
        raise ValueError("Caption dimensions must be between 1 and 16384")
    formats = ("srt", "ass") if args.format == "both" else (args.format,)
    outputs = {ext: check_output(args.output + "." + ext, args.overwrite) for ext in formats}
    if local_file(args.words) in outputs.values():
        raise ValueError("Caption outputs must not replace their transcript input")
    words = [w for segment in load_words(args.words) for w in segment["words"]]
    design_file = safe_path(Path(__file__).resolve().parent.parent, "brand", "design.json")
    design = json.loads(design_file.read_text(encoding="utf8")) if design_file.exists() else {}
    result, count = render_captions(words, design, args.max_chars, width, height, args.key, formats)
    for ext, path in outputs.items():
        write_text(path, result[ext], args.overwrite)
    print(f"{count} caption lines -> " + " + ".join(str(p) for p in outputs.values()))


if __name__ == "__main__":
    main()
