import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest

TOOLS = Path(__file__).resolve().parents[1] / "tools"
sys.path.insert(0, str(TOOLS))
import captions
import gif2mp4
import media_safety as safety
import transcribe


class MediaSafetyTests(unittest.TestCase):
    def setUp(self):
        self.directory = tempfile.TemporaryDirectory(prefix="edit-media-test-")
        self.root = Path(self.directory.name)

    def tearDown(self):
        self.directory.cleanup()

    def words(self, word="hello", start=0, end=.5):
        path = self.root / "words.json"
        path.write_text(json.dumps([{"words": [{"w": word, "s": start, "e": end}]}]), encoding="utf8")
        return path

    def test_output_requires_opt_in_and_failure_keeps_original(self):
        dest = self.root / "result.txt"
        dest.write_text("original")
        with self.assertRaises(FileExistsError):
            safety.write_text(dest, "replacement")
        with self.assertRaises(RuntimeError):
            with safety.output_file(dest, overwrite=True) as temp:
                temp.write_text("partial")
                raise RuntimeError("encoder failed")
        self.assertEqual(dest.read_text(), "original")
        self.assertFalse(list(self.root.glob(".edit-kit-*")))

    def test_output_does_not_clobber_file_created_during_processing(self):
        dest = self.root / "result.txt"
        with self.assertRaises(FileExistsError):
            with safety.output_file(dest) as temp:
                temp.write_text("generated")
                dest.write_text("other writer")
        self.assertEqual(dest.read_text(), "other writer")

    def test_output_replacement_does_not_write_through_hardlink(self):
        original = self.root / "private.txt"
        original.write_text("private")
        dest = self.root / "output.txt"
        os.link(original, dest)
        safety.write_text(dest, "new output", overwrite=True)
        self.assertEqual(original.read_text(), "private")
        self.assertEqual(dest.read_text(), "new output")

    def test_symlink_files_and_parents_rejected_even_with_overwrite(self):
        private = self.root / "private.txt"
        private.write_text("keep")
        link = self.root / "output.txt"
        link.symlink_to(private)
        with self.assertRaises(ValueError):
            safety.write_text(link, "bad", overwrite=True)
        parent = self.root / "linked"
        parent.symlink_to(self.root, target_is_directory=True)
        with self.assertRaises(ValueError):
            safety.write_text(parent / "other.txt", "bad")
        self.assertEqual(private.read_text(), "keep")

    def test_explicit_sibling_path_allowed_but_link_dotdot_rejected(self):
        script = self.root / "script.txt"
        script.write_text("voice script")
        audio = self.root / "audio"
        audio.mkdir()
        self.assertEqual(safety.local_file(audio / ".." / "script.txt"), script)
        (self.root / "link").symlink_to(audio, target_is_directory=True)
        with self.assertRaises(ValueError):
            safety.local_file(self.root / "link" / ".." / "script.txt")

    def test_urls_and_playlists_rejected_before_model_loading(self):
        for value in ("https://example.com/voice.mp3", "file:///etc/passwd", "pipe:0"):
            with self.subTest(value=value), self.assertRaises(ValueError):
                transcribe.main([value])
        playlist = self.root / "voice.m3u8"
        playlist.write_text("#EXTM3U\nhttps://example.com/media")
        with self.assertRaises(ValueError):
            safety.media_input(playlist)

    def test_invalid_transcript_times_and_empty_text_rejected(self):
        for word, start, end in (("", 0, 1), ("a", -1, 1), ("a", 2, 1), ("a", float("nan"), 1), ("a", 0, float("inf"))):
            with self.subTest(word=word, start=start, end=end), self.assertRaises(ValueError):
                safety.load_words(self.words(word, start, end))

    def test_caption_html_is_literal_and_newlines_cannot_add_events(self):
        words = [{"w": "<b>hello</b>\n\nDialogue: fake", "s": 0, "e": 1}]
        result, _ = captions.render_captions(words, {})
        self.assertIn("&lt;b&gt;hello&lt;/b&gt; Dialogue: fake", result["srt"])
        self.assertEqual(sum(line.startswith("Dialogue:") for line in result["ass"].splitlines()), 1)

    def test_ass_override_payload_rejected_and_srt_preserves_literal(self):
        for text in (r"{\p1}m 0 0 l 20 20", r"hello\Nhidden", "hello\x00"):
            with self.subTest(text=text), self.assertRaises(ValueError):
                captions.render_captions([{"w": text, "s": 0, "e": 1}], {})
        result, _ = captions.render_captions([{"w": r"{\p1}", "s": 0, "e": 1}], {}, formats=("srt",))
        self.assertIn(r"{\p1}", result["srt"])

    def test_brand_cannot_inject_ass_style_lines(self):
        for design in ({"font_body": "Arial\n[Events]"}, {"font_body": "Arial,40"},
                       {"text": "#fff\nDialogue: evil"}, {"caption_size": 0},
                       {"caption_position": "bottom\n[Events]"}):
            with self.subTest(design=design), self.assertRaises(ValueError):
                captions.caption_settings(design)

    def test_caption_validation_precedes_all_output_writes(self):
        word_file = self.words(r"{\p1}")
        with self.assertRaises(ValueError):
            captions.main([str(word_file), str(self.root / "captions")])
        self.assertFalse((self.root / "captions.srt").exists())
        self.assertFalse((self.root / "captions.ass").exists())

    def test_gif_duration_validation_precedes_decoder_and_output(self):
        for duration in ("nan", "inf", "0", "-1", "601"):
            with self.subTest(duration=duration), self.assertRaises(ValueError):
                gif2mp4.main([str(self.root / "missing.gif"), str(self.root / "out.mp4"), duration])
        self.assertFalse((self.root / "out.mp4").exists())

    @unittest.skipUnless(shutil.which("ffmpeg") and shutil.which("ffprobe"), "FFmpeg is not installed")
    def test_real_gif_conversion_and_existing_output_preservation(self):
        try:
            from PIL import Image
        except ImportError:
            self.skipTest("Pillow is not installed")
        source = self.root / "sample.gif"
        frames = [Image.new("RGB", (32, 32), color) for color in ("red", "blue")]
        frames[0].save(source, save_all=True, append_images=frames[1:], duration=100, loop=0)
        dest = self.root / "sample.mp4"
        gif2mp4.main([str(source), str(dest), "0.6"])
        before = dest.read_bytes()
        self.assertGreater(len(before), 100)
        with self.assertRaises(FileExistsError):
            gif2mp4.main([str(source), str(dest), "0.6"])
        self.assertEqual(dest.read_bytes(), before)
        probe = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", str(dest)], capture_output=True, text=True, check=True)
        self.assertAlmostEqual(float(probe.stdout), .6, delta=.05)

    @unittest.skipUnless(shutil.which("ffmpeg") and shutil.which("ffprobe"), "FFmpeg is not installed")
    def test_real_tightening_keeps_source_and_refuses_unapproved_rerun(self):
        source = self.root / "voice.mp3"
        subprocess.run(["ffmpeg", "-nostdin", "-v", "error", "-f", "lavfi", "-i",
                        "sine=frequency=500:duration=2.2", "-af", "volume=enable='between(t,0.6,1.6)':volume=0", str(source)], check=True)
        words = [{"words": [{"w": "hello", "s": .1, "e": .5}, {"w": "world", "s": 1.7, "e": 2.1}]}]
        (self.root / "words.json").write_text(json.dumps(words))
        command = [sys.executable, str(TOOLS / "tighten.py"), "--output-dir", "revision_02"]
        subprocess.run(command, cwd=self.root, capture_output=True, text=True, check=True)
        out = self.root / "revision_02" / "voice_tight.wav"
        before = out.read_bytes()
        probe = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", str(out)], capture_output=True, text=True, check=True)
        self.assertLess(float(probe.stdout), 1.8)
        self.assertEqual(json.loads((self.root / "words.json").read_text()), words)
        result = subprocess.run(command, cwd=self.root, capture_output=True, text=True)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("--overwrite", result.stderr)
        self.assertEqual(out.read_bytes(), before)


if __name__ == "__main__":
    unittest.main()
