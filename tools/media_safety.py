"""Local media, transcript validation and non-destructive output helpers."""
from contextlib import contextmanager
import json
import math
import os
from pathlib import Path
import re
import stat
import tempfile

from edit_kit.safety import safe_root, safe_path

# Force a media demuxer, so a renamed playlist cannot fetch remote or local URLs.
MEDIA_FORMATS = {
    ".mp3": "mp3", ".wav": "wav", ".flac": "flac", ".ogg": "ogg",
    ".opus": "ogg", ".aac": "aac", ".aif": "aiff", ".aiff": "aiff",
    ".mp4": "mov", ".m4a": "mov", ".mov": "mov", ".m4v": "mov",
    ".webm": "matroska", ".mkv": "matroska", ".avi": "avi",
}


def local_path(value):
    value = os.fspath(value)
    if re.match(r"^[A-Za-z][A-Za-z0-9+.-]*:", value) and not (
        os.name == "nt" and re.match(r"^[A-Za-z]:[\\/]", value)
    ):
        raise ValueError("Use a local file path, not a URL or protocol")
    path = Path(value).absolute()
    # Explicit CLI paths may name a sibling (e.g. ../script.txt). Inspect the
    # lexical ancestors before collapsing '..', so link/../ cannot hide a link.
    for item in (*reversed(path.parents), path):
        try:
            info = item.lstat()
        except FileNotFoundError:
            continue
        reparse = getattr(info, "st_file_attributes", 0) & getattr(stat, "FILE_ATTRIBUTE_REPARSE_POINT", 0x400)
        if stat.S_ISLNK(info.st_mode) or reparse:
            raise ValueError(f"Symlinks and junctions are not allowed: {item}")
    path = Path(os.path.abspath(path))
    return safe_path(safe_root(path.parent), path.name)


def local_file(value):
    path = local_path(value)
    if not path.is_file():
        raise ValueError(f"Expected an existing regular file: {path}")
    return path


def media_input(value):
    path = local_file(value)
    fmt = MEDIA_FORMATS.get(path.suffix.lower())
    if not fmt:
        raise ValueError(f"Unsupported local media type: {path.suffix}")
    return ["-protocol_whitelist", "file,pipe", "-f", fmt, "-i", str(path)]


def finite_number(value, label, minimum=0, maximum=None):
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ValueError(f"{label} must be a number")
    if not math.isfinite(value) or value < minimum or (maximum is not None and value > maximum):
        raise ValueError(f"{label} is outside the supported range")
    return value


def load_words(value):
    data = json.loads(local_file(value).read_text(encoding="utf8"))
    if not isinstance(data, list) or not data:
        raise ValueError("Transcript must contain at least one segment")
    last = -1.0
    for segment in data:
        if not isinstance(segment, dict) or not isinstance(segment.get("words"), list) or not segment["words"]:
            raise ValueError("Every transcript segment must contain words")
        for word in segment["words"]:
            if not isinstance(word, dict) or not isinstance(word.get("w"), str) or not word["w"].strip():
                raise ValueError("Transcript words must be nonempty text")
            start = finite_number(word.get("s"), "Word start")
            end = finite_number(word.get("e"), "Word end")
            if start < last or end < start:
                raise ValueError("Transcript word times must be ordered and nonnegative")
            last = start
    return data


def check_output(value, overwrite=False):
    path = local_path(value)
    if path.exists():
        if not path.is_file():
            raise ValueError(f"Output is not a regular file: {path}")
        if not overwrite:
            raise FileExistsError(f"Output already exists: {path}; choose a new name or pass --overwrite")
    return path


@contextmanager
def output_file(value, overwrite=False):
    """Write to a private temporary file; publish only after successful processing."""
    dest = check_output(value, overwrite)
    dest.parent.mkdir(parents=True, exist_ok=True)
    dest = check_output(dest, overwrite)
    fd, name = tempfile.mkstemp(prefix=".edit-kit-", suffix=dest.suffix, dir=dest.parent)
    os.close(fd)
    temp = Path(name)
    try:
        yield temp
        dest = check_output(dest, overwrite)
        if overwrite:
            os.replace(temp, dest)
        else:
            # Atomic no-clobber publication if another process created dest meanwhile.
            os.link(temp, dest)
    finally:
        temp.unlink(missing_ok=True)


def write_text(value, text, overwrite=False):
    with output_file(value, overwrite) as temp:
        temp.write_text(text, encoding="utf8")
