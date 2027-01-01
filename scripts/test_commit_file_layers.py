import argparse
from contextlib import redirect_stdout
import io
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

from commit_file_layers import build, move_layer
from prepare_file_layers import prepare_layers


class CommitLayerTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        root = Path(self.temporary.name)
        self.original = root / "original"
        self.workspace = root / "workspace"
        self.original.mkdir()
        for name in ("a.bin", "b.bin"):
            (self.original / name).write_bytes(name.encode())
        prepare_layers(self.original, self.workspace, layer_bytes=5)

    def test_move_removes_source_and_logs_each_file(self) -> None:
        destination = self.workspace.parent / "image"
        output = io.StringIO()
        with redirect_stdout(output):
            move_layer(
                self.workspace / "layer-00.txt", self.original, destination, True,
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
                self.workspace / "layer-00.txt", self.original,
                self.workspace.parent / "image", True,
            )
        self.assertTrue((self.original / "b.bin").exists())

    def test_commit_failure_stops_and_does_not_block_retry(self) -> None:
        calls = []

        def fake_command(*args: str, capture: bool = False) -> str:
            calls.append(args)
            if args[1] == "commit":
                raise subprocess.CalledProcessError(1, args)
            return ""

        args = argparse.Namespace(
            source_dir=self.original, workspace_dir=self.workspace,
            destination="/hf_hub/model", image="example/model:tag", push="true",
            cleanup=True, partition=False, layers_per_image=3, gdrive=False,
        )
        with patch("commit_file_layers.command", side_effect=fake_command):
            with self.assertRaises(subprocess.CalledProcessError):
                build(args)
        self.assertFalse((self.workspace.parent / ".commit-build.json").exists())
        self.assertNotIn("push", [call[1] for call in calls])
        self.assertTrue((self.workspace / "layer-01.txt").exists())
        with patch("commit_file_layers.command", side_effect=fake_command):
            with self.assertRaises(subprocess.CalledProcessError):
                build(args)

    def test_copy_mode_retains_all_sources(self) -> None:
        destination = self.workspace.parent / "image"
        move_layer(
            self.workspace / "layer-00.txt", self.original, destination, False,
        )
        self.assertEqual((destination / "a.bin").read_bytes(), b"a.bin")
        self.assertTrue((self.original / "a.bin").exists())

    def test_invalid_destination_fails_before_docker_operations(self) -> None:
        args = argparse.Namespace(
            source_dir=self.original, workspace_dir=self.workspace,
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
            source_dir=self.original, workspace_dir=self.workspace,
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
            source_dir=self.original, workspace_dir=self.workspace,
            destination="/data", image="example/model:tag", push="false",
            cleanup=False, partition=False, layers_per_image=3, gdrive=False,
        )
        with patch("commit_file_layers.command", side_effect=fake_command):
            build(args)
        commits = [call for call in calls if call[1] == "commit"]
        self.assertEqual(len(commits), 2)
        self.assertIn("--no-pause", commits[-1])
        self.assertNotIn("--pause=false", commits[-1])
        self.assertNotIn("--change", commits[0])
        change = commits[-1][commits[-1].index("--change") + 1]
        self.assertTrue(change.startswith("CMD "))
        self.assertEqual(json.loads(change[4:])[-1], "/data")
        self.assertEqual(commits[-1].count("--change"), 1)
        create = next(call for call in calls if call[1] == "create")
        self.assertNotIn("--entrypoint", create)
        self.assertEqual(create[-1], "python:3.10")
        tag = next(call for call in calls if call[1] == "tag")
        self.assertEqual(tag[2], "sha256:" + "a" * 64)

    def test_partition_cleanup_and_summary(self) -> None:
        for partition, push in ((True, "true"), (True, "false"), (False, "true")):
            with self.subTest(partition=partition, push=push):
                calls = []
                summary = self.workspace.parent / "summary.md"
                summary.write_text("")

                def fake_command(*args: str, capture: bool = False) -> str:
                    calls.append(args)
                    return "sha256:" + "a" * 64 if capture else ""

                args = argparse.Namespace(
                    source_dir=self.original, workspace_dir=self.workspace,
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

    def test_build_usage_reports_build_directory(self) -> None:
        build_dir = self.workspace.parent / "build with spaces"
        build_dir.mkdir()
        result = subprocess.run(
            [
                sys.executable, "-c",
                "from pathlib import Path; import sys; "
                "from commit_file_layers import report_build_usage; "
                "report_build_usage(*(Path(arg) for arg in sys.argv[1:]))",
                str(self.original), str(self.workspace),
            ],
            cwd=Path(__file__).parent, check=True, text=True, capture_output=True,
            env={**os.environ, "BUILD_DIR": str(build_dir)},
        )
        self.assertIn("Disk usage after build step", result.stdout)
        self.assertIn("Build directory usage:", result.stdout)
        self.assertIn(str(build_dir), result.stdout)


if __name__ == "__main__":
    unittest.main()
