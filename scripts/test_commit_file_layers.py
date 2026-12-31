import argparse
from contextlib import redirect_stdout
import io
import os
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest.mock import patch

from commit_file_layers import build, env_change, move_layer
from prepare_file_layers import prepare_layers


class CommitLayerTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        root = Path(self.temporary.name)
        self.original = root / "original"
        self.filtered = root / "filtered"
        self.context = root / "context"
        self.original.mkdir()
        self.filtered.mkdir()
        for name in ("a.bin", "b.bin"):
            (self.original / name).write_bytes(name.encode())
            os.link(self.original / name, self.filtered / name)
        prepare_layers(self.filtered, self.context, layer_bytes=5)

    def test_move_removes_all_source_links_and_logs_each_file(self) -> None:
        destination = self.context.parent / "image"
        output = io.StringIO()
        with redirect_stdout(output):
            move_layer(
                self.context / "layer-00.txt", self.context / "layers/0000",
                [self.filtered, self.original], destination, True,
            )
        self.assertEqual((destination / "a.bin").read_bytes(), b"a.bin")
        for path in (self.original / "a.bin", self.filtered / "a.bin", self.context / "layers/0000/a.bin"):
            self.assertFalse(path.exists())
        self.assertTrue((self.original / "b.bin").exists())
        self.assertIn("Moving ", output.getvalue())
        self.assertIn("Moved a.bin", output.getvalue())
        self.assertEqual(output.getvalue().count("Removed source link:"), 2)

    def test_changed_source_is_not_deleted(self) -> None:
        (self.original / "a.bin").unlink()
        (self.original / "a.bin").write_bytes(b"replacement")
        with self.assertRaisesRegex(ValueError, "Source changed"):
            move_layer(
                self.context / "layer-00.txt", self.context / "layers/0000",
                [self.filtered, self.original], self.context.parent / "image", True,
            )
        self.assertEqual((self.original / "a.bin").read_bytes(), b"replacement")
        self.assertTrue((self.filtered / "a.bin").exists())

    def test_commit_failure_preserves_recovery_state_and_stops(self) -> None:
        calls = []

        def fake_command(*args: str, capture: bool = False) -> str:
            calls.append(args)
            if args[1] == "commit":
                raise subprocess.CalledProcessError(1, args)
            return ""

        args = argparse.Namespace(
            source_dir=self.original, filtered_dir=self.filtered, context_dir=self.context,
            destination="/hf_hub/model", image="example/model:tag", push="true",
            cleanup=True, partition=False, layers_per_image=3, gdrive=False,
        )
        with patch("commit_file_layers.command", side_effect=fake_command):
            with self.assertRaises(subprocess.CalledProcessError):
                build(args)
        state = (self.context.parent / ".commit-build.json").read_text()
        self.assertIn('"layer": 0', state)
        self.assertIn('"container": "model-layer-', state)
        self.assertNotIn("push", [call[1] for call in calls])
        self.assertTrue((self.context / "layer-01.txt").exists())
        with self.assertRaisesRegex(ValueError, "Unfinished commit build"):
            build(args)

    def test_copy_mode_retains_all_sources(self) -> None:
        destination = self.context.parent / "image"
        move_layer(
            self.context / "layer-00.txt", self.context / "layers/0000",
            [self.filtered, self.original], destination, False,
        )
        self.assertEqual((destination / "a.bin").read_bytes(), b"a.bin")
        for path in (self.original / "a.bin", self.filtered / "a.bin", self.context / "layers/0000/a.bin"):
            self.assertTrue(path.exists())

    def test_metadata_preserves_dollar_and_unicode(self) -> None:
        self.assertEqual(env_change("FILE_NAME", "café $file.bin"), 'ENV FILE_NAME="café \\$file.bin"')

    def test_invalid_destination_fails_before_docker_operations(self) -> None:
        args = argparse.Namespace(
            source_dir=self.original, filtered_dir=self.filtered, context_dir=self.context,
            destination="/hf_hub", image="example/model:tag", push="false",
            cleanup=True, partition=False, layers_per_image=3, gdrive=False,
        )
        with patch("commit_file_layers.command") as docker:
            with self.assertRaisesRegex(ValueError, "must include a model identifier"):
                build(args)
            docker.assert_not_called()
        self.assertTrue((self.original / "a.bin").exists())

    def test_invalid_image_fails_before_docker_operations(self) -> None:
        args = argparse.Namespace(
            source_dir=self.original, filtered_dir=self.filtered, context_dir=self.context,
            destination="/data", image="example/model:bad:tag", push="false",
            cleanup=True, partition=False, layers_per_image=3, gdrive=False,
        )
        with patch("commit_file_layers.command") as docker:
            with self.assertRaisesRegex(ValueError, "Invalid output"):
                build(args)
            docker.assert_not_called()
        self.assertTrue((self.original / "a.bin").exists())

    def test_commit_stdout_warning_does_not_hide_image_id(self) -> None:
        calls = []

        def fake_command(*args: str, capture: bool = False) -> str:
            calls.append(args)
            return "deprecated flag warning\nsha256:" + "a" * 64 if capture else ""

        args = argparse.Namespace(
            source_dir=self.original, filtered_dir=self.filtered, context_dir=self.context,
            destination="/data", image="example/model:tag", push="false",
            cleanup=False, partition=False, layers_per_image=3, gdrive=False,
        )
        with patch("commit_file_layers.command", side_effect=fake_command):
            build(args)
        tag = next(call for call in calls if call[1] == "tag")
        self.assertEqual(tag[2], "sha256:" + "a" * 64)


if __name__ == "__main__":
    unittest.main()
