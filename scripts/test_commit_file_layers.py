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
        self.context = root / "context"
        self.original.mkdir()
        for name in ("a.bin", "b.bin"):
            (self.original / name).write_bytes(name.encode())
        prepare_layers(self.original, self.context, layer_bytes=5)

    def test_move_removes_source_and_logs_each_file(self) -> None:
        destination = self.context.parent / "image"
        output = io.StringIO()
        with redirect_stdout(output):
            move_layer(
                self.context / "layer-00.txt", self.original, destination, True,
            )
        self.assertEqual((destination / "a.bin").read_bytes(), b"a.bin")
        self.assertFalse((self.original / "a.bin").exists())
        self.assertTrue((self.original / "b.bin").exists())
        self.assertIn("Moving ", output.getvalue())
        self.assertIn("Moved a.bin", output.getvalue())

    def test_missing_source_is_rejected(self) -> None:
        (self.original / "a.bin").unlink()
        with self.assertRaisesRegex(ValueError, "Source changed"):
            move_layer(
                self.context / "layer-00.txt", self.original,
                self.context.parent / "image", True,
            )
        self.assertTrue((self.original / "b.bin").exists())

    def test_commit_failure_preserves_recovery_state_and_stops(self) -> None:
        calls = []

        def fake_command(*args: str, capture: bool = False) -> str:
            calls.append(args)
            if args[1] == "commit":
                raise subprocess.CalledProcessError(1, args)
            return ""

        args = argparse.Namespace(
            source_dir=self.original, context_dir=self.context,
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
            self.context / "layer-00.txt", self.original, destination, False,
        )
        self.assertEqual((destination / "a.bin").read_bytes(), b"a.bin")
        self.assertTrue((self.original / "a.bin").exists())

    def test_metadata_preserves_dollar_and_unicode(self) -> None:
        self.assertEqual(env_change("FILE_NAME", "café $file.bin"), 'ENV FILE_NAME="café \\$file.bin"')

    def test_invalid_destination_fails_before_docker_operations(self) -> None:
        args = argparse.Namespace(
            source_dir=self.original, context_dir=self.context,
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
            source_dir=self.original, context_dir=self.context,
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
            source_dir=self.original, context_dir=self.context,
            destination="/data", image="example/model:tag", push="false",
            cleanup=False, partition=False, layers_per_image=3, gdrive=False,
        )
        with patch("commit_file_layers.command", side_effect=fake_command):
            build(args)
        commit = next(call for call in calls if call[1] == "commit")
        self.assertIn("--no-pause", commit)
        self.assertNotIn("--pause=false", commit)
        tag = next(call for call in calls if call[1] == "tag")
        self.assertEqual(tag[2], "sha256:" + "a" * 64)

    def test_partition_cleanup_and_summary(self) -> None:
        for partition, push in ((True, "true"), (True, "false"), (False, "true")):
            with self.subTest(partition=partition, push=push):
                calls = []
                summary = self.context.parent / "summary.md"
                summary.write_text("")

                def fake_command(*args: str, capture: bool = False) -> str:
                    calls.append(args)
                    return "sha256:" + "a" * 64 if capture else ""

                args = argparse.Namespace(
                    source_dir=self.original, context_dir=self.context,
                    destination="/data", image="example/model:tag", push=push,
                    cleanup=False, partition=partition, layers_per_image=1, gdrive=False,
                )
                with patch("commit_file_layers.command", side_effect=fake_command), patch.dict(
                    os.environ, GITHUB_STEP_SUMMARY=str(summary),
                ):
                    build(args)
                images = (
                    ["example/model:tag.00", "example/model:tag.01"]
                    if partition else ["example/model:tag"]
                )
                self.assertEqual(
                    [call[-1] for call in calls if call[:2] == ("docker", "tag")], images,
                )
                for image in images:
                    self.assertIn(f"- Image: `{image}`\n", summary.read_text())
                if partition and push == "true":
                    for image in images:
                        index = calls.index(("docker", "push", image))
                        self.assertEqual(calls[index + 1], ("docker", "rmi", image))
                        self.assertEqual(calls[index + 2], ("docker", "image", "prune", "-f"))
                    first_prune = calls.index(("docker", "image", "prune", "-f"))
                    creates = [i for i, call in enumerate(calls) if call[:2] == ("docker", "create")]
                    self.assertLess(first_prune, creates[1])
                else:
                    self.assertFalse(any(call[:2] == ("docker", "rmi") for call in calls))
                    self.assertFalse(any(call[:3] == ("docker", "image", "prune") for call in calls))


if __name__ == "__main__":
    unittest.main()
