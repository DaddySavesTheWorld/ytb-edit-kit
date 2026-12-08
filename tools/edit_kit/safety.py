"""Local input and output checks shared by the edit kit.

These checks assume another process is not concurrently replacing directories.
They are not a sandbox for explicitly trusted Python project code.
"""
import math
from html.parser import HTMLParser
import os
from pathlib import Path, PurePosixPath
import re
import shutil
import stat
import tempfile
import unicodedata
from urllib.parse import quote, unquote


class SafetyError(ValueError):
    pass


MEDIA_EXTENSIONS = {".png", ".jpg", ".jpeg", ".webp", ".gif", ".avif", ".bmp",
                    ".mp4", ".webm", ".mov", ".m4v", ".mkv", ".avi",
                    ".wav", ".mp3", ".ogg", ".m4a", ".aac", ".flac"}


def _path(value):
    try:
        text = os.fspath(value)
    except TypeError as exc:
        raise SafetyError("Expected a local filesystem path.") from exc
    if not isinstance(text, str) or not text or any(ord(c) < 32 or ord(c) == 127 for c in text):
        raise SafetyError("Path is empty or contains control characters.")
    if os.name != "nt" and "\\" in text:
        raise SafetyError("Backslashes are not allowed in paths on this platform.")
    path = Path(text)
    if ".." in path.parts or any(":" in p for p in path.parts if p != path.anchor):
        raise SafetyError("Paths must not contain '..' or alternate data streams.")
    return path


def _reject_links(path):
    for item in (*reversed(path.parents), path):
        try:
            info = item.lstat()
        except FileNotFoundError:
            continue
        except OSError as exc:
            raise SafetyError(f"Cannot inspect path: {item}") from exc
        reparse = getattr(info, "st_file_attributes", 0) & getattr(stat, "FILE_ATTRIBUTE_REPARSE_POINT", 0x400)
        if stat.S_ISLNK(info.st_mode) or reparse:
            raise SafetyError(f"Symlinks and junctions are not allowed: {item}")


def safe_root(path):
    """Validate a chosen directory before resolution; missing directories are OK."""
    path = Path(os.path.abspath(_path(path)))
    _reject_links(path)
    if path.exists() and not path.is_dir():
        raise SafetyError(f"Expected a directory: {path}")
    return path.resolve()


def safe_path(root, *parts):
    """Return an absolute contained path without creating it or following links."""
    root = safe_root(root)
    path = root.joinpath(*(_path(part) for part in parts))
    try:
        path.relative_to(root)
        _reject_links(path)
        path.resolve().relative_to(root)
    except (OSError, RuntimeError, ValueError) as exc:
        raise SafetyError(f"Path must stay inside {root} and not use symlinks: {path}") from exc
    return path


def ensure_dir(root, *parts):
    path = safe_path(root, *parts)
    if path.exists() and not path.is_dir():
        raise SafetyError(f"Expected an output directory: {path}")
    path.mkdir(parents=True, exist_ok=True)
    return safe_path(root, path)


def _output(root, path):
    path = safe_path(root, path)
    if path.exists() and not path.is_file():
        raise SafetyError(f"Expected a regular output file: {path}")
    return path


def atomic_write(root, path, data):
    """Replace a file atomically; never write through an existing hardlink."""
    if not isinstance(data, (str, bytes)):
        raise SafetyError("File contents must be text or bytes.")
    payload = data.encode("utf-8") if isinstance(data, str) else data
    path = _output(root, path)
    parent = ensure_dir(root, path.parent)
    fd, tmp = tempfile.mkstemp(prefix=".write-", dir=parent)
    try:
        with os.fdopen(fd, "wb") as stream:
            stream.write(payload)
        _output(root, path)
        os.replace(tmp, path)
    finally:
        if os.path.exists(tmp):
            os.unlink(tmp)
    return path


def atomic_copy(source_root, source, dest_root, dest):
    """Copy a regular file through a temporary file, without following links."""
    source = safe_path(source_root, source)
    if not source.is_file():
        raise SafetyError(f"Expected a regular input file: {source}")
    dest = _output(dest_root, dest)
    parent = ensure_dir(dest_root, dest.parent)
    fd, tmp = tempfile.mkstemp(prefix=".copy-", dir=parent)
    try:
        with os.fdopen(fd, "wb") as out, source.open("rb") as inp:
            shutil.copyfileobj(inp, out)
        _output(dest_root, dest)
        os.replace(tmp, dest)
    finally:
        if os.path.exists(tmp):
            os.unlink(tmp)
    return dest


def asset_path(value):
    """Validate a relative POSIX asset filename, not a URL or HTML fragment."""
    if (type(value) is not str or not value or any(c in value for c in '\\:<>"|')
            or any(unicodedata.category(c).startswith("C") for c in value)):
        raise SafetyError("Asset references must be ordinary relative filenames.")
    path = PurePosixPath(value)
    if path.is_absolute() or any(p in {"", ".", ".."} for p in value.split("/")):
        raise SafetyError("Asset references must stay inside the assets directory.")
    if path.suffix.lower() not in MEDIA_EXTENSIONS:
        raise SafetyError(f"Unsupported media file extension: {path.suffix}")
    return path.as_posix()


def asset_url(value):
    return "assets/" + quote(asset_path(value), safe="/")


def identifier(value, label="Identifier", allow_empty=False):
    if type(value) is not str or not re.fullmatch(r"[A-Za-z0-9_-]{0,100}" if allow_empty else r"[A-Za-z0-9_-]{1,100}", value):
        raise SafetyError(f"{label} must use only ASCII letters, digits, '_' and '-'.")
    return value


def number(value, label="Value"):
    if type(value) not in {int, float} or not math.isfinite(value):
        raise SafetyError(f"{label} must be a finite number.")
    return value


def validate_data(value, label="Project data", _depth=0):
    """Reject executable objects, cyclic/excessively nested data and NaN/Infinity."""
    if _depth > 30:
        raise SafetyError(f"{label} is too deeply nested.")
    if type(value) in {str, int, bool, type(None)}:
        return value
    if type(value) is float:
        number(value, label)
        return value
    if type(value) in {list, tuple, set, frozenset}:
        for item in value:
            validate_data(item, label, _depth + 1)
        return value
    if type(value) is dict:
        for key, item in value.items():
            if type(key) not in {str, int}:
                raise SafetyError(f"{label} keys must be strings or integers.")
            validate_data(item, label, _depth + 1)
        return value
    raise SafetyError(f"{label} must contain only plain data values.")


def safe_style(value):
    """Allow static presentation CSS, never URLs, escapes or executable syntax."""
    if (type(value) is not str or not re.fullmatch(r"[A-Za-z0-9 .#%(),:+*/;!_\-]*", value)
            or re.search(r"url|expression|import|binding|behavior", value, re.IGNORECASE)):
        raise SafetyError("Inline styles may contain only static presentation CSS.")
    return value


class _FragmentCheck(HTMLParser):
    tags = {"div", "span", "b", "i", "em", "u", "small", "strong", "br", "h4", "mark",
            "video", "img", "svg", "path", "line", "circle", "rect", "g", "polyline", "polygon", "ellipse"}
    attrs = {"id", "class", "style", "src", "alt", "muted", "playsinline", "viewbox", "width", "height",
             "fill", "stroke", "stroke-width", "stroke-linecap", "stroke-linejoin", "stroke-dasharray",
             "stroke-dashoffset", "pathlength", "fill-rule", "clip-rule", "transform", "d", "points",
             "x", "y", "x1", "x2", "y1", "y2", "cx", "cy", "r", "rx", "ry", "opacity",
             "data-start", "data-duration", "data-media-start", "data-track-index"}
    numeric = {"x", "y", "x1", "x2", "y1", "y2", "cx", "cy", "r", "rx", "ry", "opacity",
               "pathlength", "stroke-width", "stroke-dashoffset", "data-start", "data-duration",
               "data-media-start", "data-track-index"}

    def handle_starttag(self, tag, attrs):
        if tag not in self.tags:
            raise SafetyError(f"Unsupported generated HTML tag: {tag}")
        seen = set()
        for key, value in attrs:
            if key not in self.attrs or key in seen:
                raise SafetyError(f"Unsupported or duplicate generated HTML attribute: {key}")
            seen.add(key)
            if value is None:
                if key not in {"muted", "playsinline"}:
                    raise SafetyError(f"Missing HTML attribute value: {key}")
                continue
            if key == "src":
                if not value.startswith("assets/"):
                    raise SafetyError("Generated media URLs must refer to local assets.")
                asset_path(unquote(value[len("assets/"):]))
            elif key == "id":
                identifier(value, "HTML ID")
            elif key == "class":
                if not re.fullmatch(r"[A-Za-z0-9_ -]*", value):
                    raise SafetyError("Invalid generated CSS class.")
            elif key == "style":
                safe_style(value)
            elif key in self.numeric:
                try:
                    number(float(value), key)
                except (ValueError, TypeError) as exc:
                    raise SafetyError(f"{key} must be numeric.") from exc
            elif key != "alt" and (any(c in value for c in '<>"\\') or "url" in value.lower()):
                raise SafetyError(f"Unsafe generated HTML attribute: {key}")

    def handle_startendtag(self, tag, attrs):
        self.handle_starttag(tag, attrs)

    def handle_endtag(self, tag):
        if tag not in self.tags:
            raise SafetyError(f"Unsupported generated HTML tag: {tag}")

    def handle_comment(self, data):
        raise SafetyError("Comments are not allowed inside generated shot fragments.")

    def handle_decl(self, decl):
        raise SafetyError("Declarations are not allowed inside generated shot fragments.")


def validate_fragment(fragment):
    parser = _FragmentCheck(convert_charrefs=True)
    parser.feed(fragment)
    parser.close()
    return fragment
