import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools" / "edit_kit"))
import new_video
import storyboard


class ProjectSafetyTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)

    def project(self):
        video = new_video.create_video(self.root / "video")
        (video / "project" / "index.html").write_text("<!doctype html>")
        (video / "shot_times.json").write_text(json.dumps([
            {"k": 0, "t": 0, "e": 2, "kind": "words", "at": "hello world"}
        ]))
        return video

    def test_new_project_and_collision_preserve_existing_files(self):
        video = new_video.create_video(self.root / "video")
        self.assertTrue((video / "audio").is_dir())
        self.assertTrue((video / "project" / "package-lock.json").is_file())
        shots = video / "shots.py"
        shots.write_text("creator edits")
        with self.assertRaises(FileExistsError):
            new_video.create_video(video)
        self.assertEqual(shots.read_text(), "creator edits")

    def test_new_project_rejects_symlink_parent_and_traversal(self):
        outside = self.root / "outside"
        outside.mkdir()
        (self.root / "linked").symlink_to(outside, target_is_directory=True)
        with self.assertRaises(ValueError):
            new_video.create_video(self.root / "linked" / "video")
        with self.assertRaises(ValueError):
            new_video.create_video(self.root / "video" / ".." / "escaped")
        self.assertEqual(list(outside.iterdir()), [])

    @staticmethod
    def fake_snapshot(project, args, **kwargs):
        from PIL import Image
        frames = Path(args[args.index("-o") + 1])
        frames.mkdir()
        Image.new("RGB", (160, 90), (20, 40, 60)).save(frames / "0001.png")

    def test_storyboards_keep_previous_outputs_and_create_valid_images(self):
        from PIL import Image
        video = self.project()
        old = video / "storyboard"
        old.mkdir()
        marker = old / "creator-note.txt"
        marker.write_text("keep me")
        with patch.object(storyboard, "run_hyperframes", side_effect=self.fake_snapshot):
            first, count = storyboard.make_storyboard(video)
            second, _ = storyboard.make_storyboard(video)
        self.assertNotEqual(first, second)
        self.assertEqual(count, 1)
        self.assertEqual(marker.read_text(), "keep me")
        with Image.open(first) as result:
            result.verify()

    def test_storyboard_rejects_symlink_output_before_running_engine(self):
        video = self.project()
        outside = self.root / "outside"
        outside.mkdir()
        (outside / "keep.jpg").write_bytes(b"original")
        (video / "storyboard").symlink_to(outside, target_is_directory=True)
        with patch.object(storyboard, "run_hyperframes") as engine:
            with self.assertRaises(ValueError):
                storyboard.make_storyboard(video)
            engine.assert_not_called()
        self.assertEqual((outside / "keep.jpg").read_bytes(), b"original")

    def test_storyboard_rejects_symlink_frames_from_renderer(self):
        video = self.project()
        outside = self.root / "outside.png"
        outside.write_bytes(b"private")

        def malicious_snapshot(project, args, **kwargs):
            frames = Path(args[args.index("-o") + 1])
            frames.mkdir()
            (frames / "0001.png").symlink_to(outside)

        with patch.object(storyboard, "run_hyperframes", side_effect=malicious_snapshot):
            with self.assertRaises(ValueError):
                storyboard.make_storyboard(video)
        self.assertEqual(outside.read_bytes(), b"private")

    def test_invalid_timings_never_start_renderer(self):
        video = self.project()
        for value in ([], [{"k": 0, "t": float("nan"), "e": 2, "kind": "words", "at": "hi"}],
                      [{"k": 0, "t": 3, "e": 2, "kind": "words", "at": "hi"}]):
            with self.subTest(value=value):
                (video / "shot_times.json").write_text(json.dumps(value))
                with patch.object(storyboard, "run_hyperframes") as engine:
                    with self.assertRaises(ValueError):
                        storyboard.make_storyboard(video)
                    engine.assert_not_called()


if __name__ == "__main__":
    unittest.main()
