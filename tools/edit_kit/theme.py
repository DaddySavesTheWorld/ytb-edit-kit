# Recolours the kit's built-in look to the creator's brand/design.json.
# The kit is written in one reference palette (a warm light page, dark ink, a gold accent, white cards);
# every colour of that palette is moved to the creator's own: page -> background, ink -> text, gold -> accent.
# Real-app chrome (dark code windows, chat apps) and signal colours (red = wrong, green = ok) stay as they are.
import hashlib
import html
import json
import pathlib
import re
import sys
import unicodedata
import urllib.error
import urllib.request
from urllib.parse import urlencode, urlsplit

if __package__:
    from .safety import SafetyError, atomic_write, safe_path, safe_root
else:
    from safety import SafetyError, atomic_write, safe_path, safe_root


def validate_font_name(value):
    """Allow real font names, never CSS, markup, URLs or control characters."""
    if (type(value) is not str or not 1 <= len(value) <= 120
            or any(c not in " -_" and unicodedata.category(c)[0] not in "LMN" for c in value)):
        raise SafetyError("Font names must contain only letters, numbers, spaces, '-' or '_'.")
    value = " ".join(value.split())
    if not value or not any(unicodedata.category(c)[0] in "LN" for c in value):
        raise SafetyError("Font name must contain a letter or number.")
    return value


def validate_color(value):
    if type(value) is not str or not re.fullmatch(r"#(?:[0-9a-fA-F]{3}|[0-9a-fA-F]{6})", value):
        raise SafetyError("Brand colors must be #RGB or #RRGGBB hexadecimal colors.")
    return value


def _font_url(url, host):
    parsed = urlsplit(url)
    if (parsed.scheme != "https" or parsed.netloc != host or parsed.fragment
            or any(ord(c) < 32 for c in url) or "\\" in url):
        raise SafetyError("Font downloads must stay on the expected Google Fonts HTTPS host.")
    if host == "fonts.gstatic.com" and not parsed.path.endswith(".woff2"):
        raise SafetyError("Only WOFF2 font files may be downloaded.")
    return url


class _FontRedirects(urllib.request.HTTPRedirectHandler):
    def __init__(self, host):
        self.host = host

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        _font_url(newurl, self.host)
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def _fetch_font_data(url, host, limit):
    _font_url(url, host)
    request = urllib.request.Request(url, headers={
        "User-Agent": "Mozilla/5.0 Chrome/120.0.0.0 Safari/537.36"})
    with urllib.request.build_opener(_FontRedirects(host)).open(request, timeout=8) as response:
        _font_url(response.geturl(), host)
        data = response.read(limit + 1)
    if len(data) > limit:
        raise SafetyError("Font response exceeds the download limit.")
    return data


def _font_faces(css, family):
    """Parse Google's limited font-face format; never embed remote CSS verbatim."""
    css = re.sub(r"/\*.*?\*/", "", css, flags=re.DOTALL)
    blocks = re.findall(r"@font-face\s*\{([^{}]*)\}", css)
    if not blocks or re.sub(r"@font-face\s*\{[^{}]*\}", "", css).strip():
        raise SafetyError("Unexpected font stylesheet content.")
    faces = []
    for block in blocks:
        props = {}
        for declaration in block.split(";"):
            if not declaration.strip():
                continue
            key, sep, value = declaration.partition(":")
            key, value = key.strip(), value.strip()
            if not sep or key in props or key not in {"font-family", "font-style", "font-weight", "font-display", "src", "unicode-range"}:
                raise SafetyError("Unexpected font-face declaration.")
            props[key] = value
        source = re.fullmatch(r"url\((https://fonts\.gstatic\.com/[^\s'\"()]+)\)\s+format\(['\"]woff2['\"]\)", props.get("src", ""))
        weight = props.get("font-weight", "400")
        style = props.get("font-style", "normal")
        ranges = props.get("unicode-range", "")
        if (not source or not re.fullmatch(r"[1-9][0-9]{0,2}(?: [1-9][0-9]{0,2})?", weight)
                or style not in {"normal", "italic"}
                or (ranges and not re.fullmatch(r"U\+[0-9A-Fa-f?]{1,6}(?:-[0-9A-Fa-f]{1,6})?(?:,\s*U\+[0-9A-Fa-f?]{1,6}(?:-[0-9A-Fa-f]{1,6})?)*", ranges))):
            raise SafetyError("Unexpected font-face value.")
        faces.append((source[1], weight, style, ranges))
    return faces

REF_BG, REF_INK, REF_AC = (0xF5, 0xF4, 0xEE), (0x1F, 0x1E, 0x1D), (0xF2, 0xC2, 0x00)
# neutrals of the reference page (between page and ink) -> placed on the creator's page->text line
PAGE = ["F5F4EE", "EFECE4", "F1EEE6", "E7E3D8", "E3DFD4", "E4E1D8", "ECE9E1", "DAD6CB", "CFCBC0", "73726C", "A3A199", "4A4945", "1F1E1D"]
CARDS = ["FFFFFF", "FFF"]
# shades of the reference gold -> the same shade of the creator's accent
GOLDS = {"F2C200": 0.0, "EDE62A": 0.12, "E8B000": -0.08, "C99A00": -0.18, "B98500": -0.25, "FBF0CC": 0.8}

def _rgb(h):
    h = validate_color(h).lstrip("#")
    if len(h) == 3: h = "".join(c * 2 for c in h)
    return tuple(int(h[i:i + 2], 16) for i in (0, 2, 4))
def _hex(c): return "#%02X%02X%02X" % tuple(max(0, min(255, round(x))) for x in c)
def _mix(a, b, k): return tuple(x + (y - x) * k for x, y in zip(a, b))
def _lum(c): return (.2126 * c[0] + .7152 * c[1] + .0722 * c[2]) / 255

# used when there's no brand/design.json yet: a clean neutral look (off-white page, near-black text, one blue accent)
NEUTRAL = {"background": "#F6F6F4", "text": "#141414", "accent": "#2563EB",
           "font_title": "Inter Black", "font_body": "Inter Bold", "font_mono": "JetBrains Mono"}

class Theme:
    def __init__(self, root):
        f = safe_path(root, "brand", "design.json")
        d = json.loads(f.read_text(encoding="utf8")) if f.exists() else {}
        if type(d) is not dict:
            raise SafetyError("brand/design.json must contain a JSON object.")
        self.found = bool(d)
        if not d: d = NEUTRAL
        self.bg, self.ink, self.ac = _rgb(d.get("background", "#F5F4EE")), _rgb(d.get("text", "#1F1E1D")), _rgb(d.get("accent", "#F2C200"))
        self.light = _lum(self.bg) > .5
        self.font_title = validate_font_name(d.get("font_title", "Montserrat Black"))
        self.font_body = validate_font_name(d.get("font_body", "Montserrat Bold"))
        self.font_mono = validate_font_name(d.get("font_mono", "JetBrains Mono"))
        self.map = {}
        span = sum((a - b) ** 2 for a, b in zip(REF_INK, REF_BG)) ** .5
        for h in PAGE:   # where the colour sits between the reference page (0) and ink (1)
            c = _rgb("#" + h); k = sum((x - y) * (z - y) for x, y, z in zip(c, REF_BG, REF_INK)) / span ** 2
            self.map[h] = _hex(_mix(self.bg, self.ink, max(0.0, min(1.0, k))))
        card = (255, 255, 255) if self.light else _mix(self.bg, self.ink, .08)
        for h in CARDS: self.map[h] = _hex(card)
        for h, k in GOLDS.items():
            self.map[h] = _hex(_mix(self.ac, (255, 255, 255), k) if k > 0 else _mix(self.ac, (0, 0, 0), -k))
            if h == "FBF0CC": self.map[h] = _hex(_mix(self.bg, self.ac, .25))
        self.rgba = {REF_INK: self.ink, REF_AC: self.ac}

    def family(self, name):   # "Montserrat Black" -> "Montserrat"
        name = validate_font_name(name)
        w = {"thin", "light", "regular", "medium", "semibold", "bold", "extrabold", "black"}
        p = name.split(); return " ".join(p[:-1]) if len(p) > 1 and p[-1].lower() in w else name

    def apply(self, text):
        def hx(m):
            h = m.group(1).upper(); return self.map.get(h, m.group(0))
        text = re.sub(r"#([0-9A-Fa-f]{6}|[0-9A-Fa-f]{3})\b", hx, text)
        def rg(m):
            c = tuple(int(x) for x in m.group(1).split(",")); new = self.rgba.get(c)
            return f"rgba({new[0]},{new[1]},{new[2]},{m.group(2)})" if new else m.group(0)
        text = re.sub(r"rgba\(\s*(\d+\s*,\s*\d+\s*,\s*\d+)\s*,\s*([\d.]+)\s*\)", lambda m: rg(m) if m else m, text)
        title, mono = self.family(self.font_title), self.family(self.font_mono)
        return text.replace('"Montserrat"', f'"{title}"').replace('"JetBrains Mono"', f'"{mono}"')

    def font_link(self):
        fams = dict.fromkeys([self.family(self.font_title), self.family(self.font_body), self.family(self.font_mono)])
        return "\n      ".join('<link rel="stylesheet" href="' + html.escape(
            "https://fonts.googleapis.com/css2?" + urlencode({"family": f, "display": "block"}), quote=True) + '" />' for f in fams)

    def font_css(self, project_dir, download=False):
        """Optionally download validated WOFF2 fonts; default uses installed fonts."""
        if not download:
            return ""
        project_dir = safe_root(project_dir)
        fams = list(dict.fromkeys([self.family(self.font_title), self.family(self.font_body), self.family(self.font_mono)]))
        css_blocks = []
        for fam in fams:
            faces = None
            for suffix in (":wght@400;500;600;700;800;900", ":wght@400;700", ""):
                url = "https://fonts.googleapis.com/css2?" + urlencode({"family": fam + suffix, "display": "block"})
                try:
                    faces = _font_faces(_fetch_font_data(url, "fonts.googleapis.com", 512 * 1024).decode("utf8"), fam)
                    break
                except (OSError, ValueError, UnicodeError):
                    continue
            if not faces:
                print(f"Font {fam!r} unavailable; using an installed font or browser fallback.", file=sys.stderr)
                continue
            for url, weight, style, ranges in faces:
                name = hashlib.sha256(url.encode("utf8")).hexdigest()[:32] + ".woff2"
                dest = safe_path(project_dir, "assets", "fonts", name)
                if dest.exists():
                    font = dest.read_bytes()
                else:
                    try:
                        font = _fetch_font_data(url, "fonts.gstatic.com", 10 * 1024 * 1024)
                    except (OSError, ValueError):
                        continue
                if not font.startswith(b"wOF2"):
                    continue
                if not dest.exists():
                    atomic_write(project_dir, dest, font)
                range_css = f"unicode-range:{ranges};" if ranges else ""
                css_blocks.append(f'@font-face{{font-family:"{fam}";font-style:{style};font-weight:{weight};font-display:block;src:url("assets/fonts/{name}") format("woff2");{range_css}}}')
        return "<style>\n" + "\n".join(css_blocks) + "\n</style>" if css_blocks else ""
