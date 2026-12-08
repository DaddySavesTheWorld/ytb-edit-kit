"""Regression checks with inert fixtures; no creator project code or network calls."""
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

KIT = Path(__file__).resolve().parents[1] / "tools" / "edit_kit"
sys.path.insert(0, str(KIT))
import safety
import theme


class ThemeSafetyTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)

    def brand(self, **values):
        (self.root / "brand").mkdir(exist_ok=True)
        (self.root / "brand" / "design.json").write_text(json.dumps(values), encoding="utf8")

    def test_neutral_theme_and_default_fonts_need_no_network_or_writes(self):
        look = theme.Theme(self.root)
        self.assertFalse(look.found)
        self.assertIn('"Inter"', look.apply('font-family:"Montserrat";color:#F2C200'))
        with patch.object(theme, "_fetch_font_data") as fetch:
            self.assertEqual(look.font_css(self.root / "missing-project"), "")
            fetch.assert_not_called()
        self.assertFalse((self.root / "missing-project").exists())

    def test_brand_cannot_close_style_or_insert_css(self):
        attacks = ['Inter</style><script>/*audit*/</script>', 'Inter";src:url(https://example.com)',
                   "Inter\nBlack", "Inter\\22", "Inter/*x*/"]
        for field in ("font_title", "font_body", "font_mono"):
            for value in attacks:
                with self.subTest(field=field, value=value):
                    self.brand(**{field: value})
                    with self.assertRaises(safety.SafetyError):
                        theme.Theme(self.root)
        self.brand(accent="#fff;background:url(https://example.com)")
        with self.assertRaises(safety.SafetyError):
            theme.Theme(self.root)

    def test_regular_unicode_font_names_and_hex_colors_work(self):
        self.brand(font_title="Noto Sans 日本語 Black", font_body="Inter Bold", accent="#abc")
        look = theme.Theme(self.root)
        self.assertEqual(look.family(look.font_title), "Noto Sans 日本語")
        self.assertEqual(look.ac, (170, 187, 204))

    def test_opted_in_font_css_is_reconstructed_from_bounded_local_fonts(self):
        look = theme.Theme(self.root)
        css = b"@font-face {font-family:'ignored';font-style:normal;font-weight:400;src:url(https://fonts.gstatic.com/s/a/font.woff2) format('woff2');unicode-range:U+0000-00FF;}"

        def fetch(url, host, limit):
            return css if host == "fonts.googleapis.com" else b"wOF2test-fixture"

        with patch.object(theme, "_fetch_font_data", side_effect=fetch):
            generated = look.font_css(self.root / "project", download=True)
        self.assertIn('src:url("assets/fonts/', generated)
        self.assertNotIn("https://", generated)
        self.assertNotIn("ignored", generated)
        self.assertTrue(list((self.root / "project" / "assets" / "fonts").glob("*.woff2")))

    def test_unexpected_remote_css_is_never_embedded_as_fallback(self):
        css = b"</style><script>/*audit*/</script><style>"
        with patch.object(theme, "_fetch_font_data", return_value=css):
            self.assertEqual(theme.Theme(self.root).font_css(self.root / "project", download=True), "")
        self.assertFalse((self.root / "project").exists())
        for url in ("http://fonts.gstatic.com/font.woff2", "https://fonts.gstatic.com.evil.test/a.woff2",
                    "https://fonts.gstatic.com@evil.test/a.woff2", "https://fonts.gstatic.com:443/a.woff2"):
            with self.subTest(url=url), self.assertRaises(safety.SafetyError):
                theme._font_url(url, "fonts.gstatic.com")


class PathSafetyTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)

    def test_media_references_are_contained_and_url_encoded(self):
        self.assertEqual(safety.asset_url("still/my #1?.png"), "assets/still/my%20%231%3F.png")
        for value in ("../escape.png", "/etc/private.png", "https://example.com/x.png", "x.svg", "x.html",
                      'x.png\" onerror="audit', "a\\x.png", "./x.png", "a//x.png"):
            with self.subTest(value=value), self.assertRaises(safety.SafetyError):
                safety.asset_path(value)

    def test_atomic_replace_preserves_existing_hardlinked_file(self):
        outside = self.root / "outside.txt"
        outside.write_text("keep")
        output = self.root / "output.txt"
        os.link(outside, output)
        safety.atomic_write(self.root, output, "new")
        self.assertEqual(outside.read_text(), "keep")
        self.assertEqual(output.read_text(), "new")

    def test_symlinks_in_ancestors_and_dangling_outputs_are_rejected(self):
        folder = self.root / "ordinary"
        folder.mkdir()
        (self.root / "linked").symlink_to(folder, target_is_directory=True)
        (self.root / "dangling").symlink_to(self.root / "absent")
        for value in (self.root / "linked" / "new", self.root / "dangling"):
            with self.subTest(value=value), self.assertRaises(safety.SafetyError):
                safety.atomic_write(self.root, value, "no")
        self.assertFalse((self.root / "absent").exists())
        self.assertEqual(list(folder.iterdir()), [])


class BuildSafetyTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.kit = self.root / "kit" / "tools" / "edit_kit"
        self.kit.mkdir(parents=True)
        for name in ("build.py", "theme.py", "kinds.py", "safety.py", "hyperframes.py"):
            shutil.copyfile(KIT / name, self.kit / name)
        shutil.copytree(KIT / "project_template", self.kit / "project_template")
        self.video = self.root / "video"
        (self.video / "audio").mkdir(parents=True)
        (self.video / "assets").mkdir()
        (self.video / "audio" / "voice.mp3").write_bytes(b"inert media fixture")
        self.words([{"w": "hello", "s": 0.0, "e": 1.0}])
        self.shots([{"at": "hello", "kind": "words", "lines": [["hello"]], "gold": {"hello"}}])
        self.project = self.video / "project"
        self.project.mkdir()
        for name in ("package.json", "package-lock.json", "hyperframes.json"):
            shutil.copyfile(KIT / "project_template" / name, self.project / name)
        gsap = self.project / "node_modules" / "gsap"
        (gsap / "dist").mkdir(parents=True)
        (gsap / "package.json").write_text(json.dumps({"name": "gsap", "version": "3.15.0"}))
        (gsap / "dist" / "gsap.min.js").write_text("/* inert GSAP fixture; never executed */")

    def shots(self, rows, extra=""):
        (self.video / "shots.py").write_text("SHOTS = " + repr(rows) + "\n" + extra, encoding="utf8")

    def words(self, rows):
        (self.video / "audio" / "words.json").write_text(json.dumps([{"words": rows}]))

    def run_build(self, trust=True, only=None):
        environment = os.environ.copy()
        environment.pop("ONLY", None)
        if only is not None:
            environment["ONLY"] = only
        environment.pop("PYTHONPATH", None)
        environment["PYTHONDONTWRITEBYTECODE"] = "1"
        command = [sys.executable, str(self.kit / "build.py"), str(self.video)]
        if trust:
            command.append("--trust-shots")
        return subprocess.run(command, cwd=self.video, env=environment, capture_output=True, text=True, timeout=20)

    def assert_rejected(self, result):
        self.assertNotEqual(result.returncode, 0, result.stdout)
        self.assertFalse((self.project / "index.html").exists())

    def test_python_execution_requires_explicit_trust(self):
        with (self.video / "shots.py").open("a") as source:
            source.write("raise RuntimeError('fixture executed')\n")
        result = self.run_build(trust=False)
        self.assert_rejected(result)
        self.assertIn("--trust-shots", result.stderr)
        self.assertNotIn("fixture executed", result.stderr)

    def test_project_modules_cannot_shadow_trusted_theme_or_kinds(self):
        for name in ("theme.py", "kinds.py", "safety.py", "hyperframes.py"):
            (self.video / name).write_text("raise RuntimeError('project module shadowed trusted code')")
        result = self.run_build()
        self.assertEqual(result.returncode, 0, result.stderr)
        output = (self.project / "index.html").read_text()
        self.assertIn('src="assets/vendor/gsap.min.js"', output)
        self.assertNotIn("https://", output)
        self.assertTrue((self.project / "assets" / "vendor" / "gsap.min.js").is_file())

    def test_bad_brand_is_rejected_before_project_python_execution(self):
        brand = self.root / "kit" / "brand"
        brand.mkdir()
        (brand / "design.json").write_text(json.dumps({"font_title": 'Inter</style><script>/*audit*/</script>'}))
        with (self.video / "shots.py").open("a") as source:
            source.write("raise RuntimeError('fixture executed')\n")
        result = self.run_build()
        self.assert_rejected(result)
        self.assertIn("Font names", result.stderr)
        self.assertNotIn("fixture executed", result.stderr)

    def test_section_traversal_is_rejected_without_output(self):
        self.shots([{"at": "hello", "kind": "words", "lines": [["hello"]]}], "SECTIONS = [('hello', '../escape')]\n")
        result = self.run_build()
        self.assert_rejected(result)
        self.assertIn("Section name", result.stderr)
        self.assertFalse((self.video / "escape.html").exists())

    def test_quoted_media_names_are_encoded_and_unsupported_assets_skipped(self):
        name = "still #1?.png"
        (self.video / "assets" / name).write_bytes(b"inert PNG fixture")
        (self.video / "assets" / "active.html").write_text("<script>/*audit*/</script>")
        self.shots([{"at": "hello", "kind": "screen", "label": "<plain text>", "src": name, "still": True}])
        result = self.run_build()
        self.assertEqual(result.returncode, 0, result.stderr)
        output = (self.project / "compositions" / "part1.html").read_text()
        self.assertIn("assets/still%20%231%3F.png", output)
        self.assertIn("&lt;plain text&gt;", output)
        self.assertFalse((self.project / "assets" / "active.html").exists())

    def test_missing_or_external_referenced_media_is_rejected(self):
        for name in ("missing.png", "../private.png", "https://example.com/still.png", "active.svg"):
            with self.subTest(name=name):
                self.shots([{"at": "hello", "kind": "screen", "label": "safe", "src": name, "still": True}])
                self.assert_rejected(self.run_build())

    def test_input_asset_symlink_is_rejected_before_project_python(self):
        outside = self.root / "outside.png"
        outside.write_bytes(b"keep")
        (self.video / "assets" / "private.png").symlink_to(outside)
        with (self.video / "shots.py").open("a") as source:
            source.write("raise RuntimeError('fixture executed')\n")
        result = self.run_build()
        self.assert_rejected(result)
        self.assertNotIn("fixture executed", result.stderr)
        self.assertEqual(outside.read_bytes(), b"keep")

    def test_output_symlink_is_rejected_without_touching_target(self):
        outside = self.root / "outside"
        outside.mkdir()
        (self.project / "compositions").symlink_to(outside, target_is_directory=True)
        self.assert_rejected(self.run_build())
        self.assertEqual(list(outside.iterdir()), [])

    def test_decreasing_or_zero_shot_timestamps_are_rejected(self):
        self.shots([{"at": "hello", "kind": "words", "lines": [["hello"]]},
                    {"at": "world", "kind": "words", "lines": [["world"]]}])
        for second in (0.0, -0.1):
            with self.subTest(second=second):
                self.words([{"w": "hello", "s": 0.0, "e": 0.5}, {"w": "world", "s": second, "e": 1.0}])
                self.assert_rejected(self.run_build())

    def test_numeric_style_injection_is_rejected(self):
        self.shots([{"at": "hello", "kind": "words", "lines": [["hello"]],
                     "size": '100px\"><script>/*audit*/</script>'}])
        self.assert_rejected(self.run_build())

    def test_only_section_timings_match_the_shifted_render(self):
        self.shots([{"at": "hello", "kind": "words", "lines": [["hello"]]},
                    {"at": "world", "kind": "words", "lines": [["world"]]}],
                   "SECTIONS = [('hello', 'first'), ('world', 'second')]\n")
        self.words([{"w": "hello", "s": 0.0, "e": 1.0}, {"w": "world", "s": 2.0, "e": 3.0}])
        result = self.run_build(only="second")
        self.assertEqual(result.returncode, 0, result.stderr)
        timings = json.loads((self.video / "shot_times.json").read_text())
        self.assertEqual(timings, [{"k": 1, "t": 0.0, "e": 2.2, "kind": "words", "at": "world"}])
        index = (self.project / "index.html").read_text()
        self.assertNotIn('compositions/first.html', index)
        self.assertIn('data-media-start="2.000"', index)


if __name__ == "__main__":
    unittest.main()
