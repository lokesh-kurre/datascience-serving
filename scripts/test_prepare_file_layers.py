from contextlib import redirect_stdout
import io
import json
from pathlib import Path
import tempfile
import unittest

from prepare_file_layers import prepare_layers


class PrepareLayersTests(unittest.TestCase):
    def test_layer_sizes_are_reported_in_decimal_gb(self) -> None:
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            source = root / "source"
            source.mkdir()
            for name, size in (("a", 1_234_567_890), ("b", 123_400_000)):
                with (source / name).open("wb") as stream:
                    stream.truncate(size)

            output = io.StringIO()
            with redirect_stdout(output):
                prepare_layers(source, root / "workspace", layer_bytes=1_300_000_000)
            self.assertEqual(
                output.getvalue().splitlines(),
                [
                    "layer-00.txt: 1 files, approximately 1.235 GB (1234567890 bytes)",
                    "layer-01.txt: 1 files, approximately 0.123 GB (123400000 bytes)",
                ],
            )

    def test_batches_write_manifests_without_staging_payloads(self) -> None:
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            model = root / "model"
            model.mkdir()
            (model / "nested").mkdir()
            (model / "empty").mkdir()
            contents = {
                "a.bin": b"a" * 6,
                "nested/b.bin": b"b" * 6,
                "space ' and\nnewline.json": b"c" * 4,
                ".hidden": b"d" * 4,
                "zero": b"",
            }
            for name, content in contents.items():
                (model / name).write_bytes(content)
            workspace = root / "workspace"
            sizes = prepare_layers(model, workspace, layer_bytes=10)

            self.assertEqual(sizes, [10, 10])
            manifests = sorted(workspace.glob("layer-*.txt"))
            self.assertEqual(
                [path.name for path in manifests], ["layer-00.txt", "layer-01.txt"]
            )
            for manifest in manifests:
                listed = [json.loads(line) for line in manifest.read_text().splitlines()]
                self.assertEqual(len(listed), len(set(listed)))
                self.assertTrue(all((model / name).exists() for name in listed))
            self.assertEqual(
                {path.name for path in workspace.iterdir()},
                {"layer-00.txt", "layer-01.txt"},
            )
            self.assertIn(
                "empty",
                [json.loads(line) for line in manifests[0].read_text().splitlines()],
            )
            self.assertFalse((workspace / "Dockerfile").exists())

    def test_default_limit_at_ten_gb_and_oversized_file_rejection(self) -> None:
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            model = root / "model"
            model.mkdir()
            shard = model / "weights.bin"
            limit = 10_000_000_000
            # Sparse files exercise the real threshold without allocating 10 GB.
            with shard.open("wb") as stream:
                stream.truncate(limit)
            self.assertEqual(
                prepare_layers(model, root / "valid"), [limit]
            )
            with shard.open("r+b") as stream:
                stream.truncate(limit + 1)
            with self.assertRaisesRegex(ValueError, "exceeding.*layer limit"):
                prepare_layers(model, root / "invalid")
            self.assertFalse((root / "invalid").exists())

    def test_natural_path_order_is_used_for_layer_assignment(self) -> None:
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            source = root / "source"
            source.mkdir()
            for name, size in (("shard-10.bin", 4), ("shard-2.bin", 6), ("shard-1.bin", 4)):
                (source / name).write_bytes(b"x" * size)
            workspace = root / "workspace"

            self.assertEqual(prepare_layers(source, workspace, layer_bytes=10), [10, 4])
            self.assertEqual(
                [json.loads(line) for line in (workspace / "layer-00.txt").read_text().splitlines()],
                ["shard-1.bin", "shard-2.bin"],
            )
            self.assertEqual(
                [json.loads(line) for line in (workspace / "layer-01.txt").read_text().splitlines()],
                ["shard-10.bin"],
            )

    def test_natural_order_is_deterministic_for_equal_numbers_and_nested_paths(self) -> None:
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            source = root / "source"
            for name in ("part-10/file", "part-2/file", "part-02/file"):
                path = source / name
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_bytes(b"x")
            workspace = root / "workspace"

            prepare_layers(source, workspace, layer_bytes=10)
            self.assertEqual(
                [json.loads(line) for line in (workspace / "layer-00.txt").read_text().splitlines()],
                ["part-02/file", "part-2/file", "part-10/file"],
            )

    def test_owned_workspace_requires_an_empty_owned_workspace(self) -> None:
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            source = root / "source"
            source.mkdir()
            (source / "file").write_bytes(b"data")
            workspace = root / "workspace"
            workspace.mkdir()
            with self.assertRaisesRegex(ValueError, "owned and empty"):
                prepare_layers(source, workspace, owned_workspace=True)
            marker = workspace / ".layered-image-workspace"
            marker.write_text("layered-image-workspace\n")
            sentinel = workspace / "other"
            sentinel.write_text("keep")
            with self.assertRaisesRegex(ValueError, "owned and empty"):
                prepare_layers(source, workspace, owned_workspace=True)
            self.assertEqual(sentinel.read_text(), "keep")
            sentinel.unlink()
            self.assertEqual(prepare_layers(source, workspace, owned_workspace=True), [4])
            self.assertTrue((workspace / "layer-00.txt").is_file())

    def test_twenty_gb_limit_groups_files_and_rejects_oversized_shards(self) -> None:
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            model = root / "model"
            model.mkdir()
            shard = model / "weights.bin"
            limit = 20_000_000_000
            with shard.open("wb") as stream:
                stream.truncate(limit)
            (model / "config.json").write_bytes(b"{}")
            self.assertEqual(
                prepare_layers(model, root / "valid", layer_bytes=limit), [2, limit]
            )
            self.assertEqual(
                sorted(path.name for path in (root / "valid").iterdir()), ["layer-00.txt", "layer-01.txt"]
            )
            with shard.open("r+b") as stream:
                stream.truncate(limit + 1)
            with self.assertRaisesRegex(ValueError, "exceeding.*20000000000-byte layer limit"):
                prepare_layers(model, root / "invalid", layer_bytes=limit)
            self.assertFalse((root / "invalid").exists())

    def test_grouping_preserves_cache_files(self) -> None:
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            model = root / "model"
            (model / ".cache").mkdir(parents=True)
            (model / ".cache/huggingface").mkdir()
            (model / ".cache/huggingface/metadata").write_bytes(b"m")
            (model / ".cache/data.bin").write_bytes(b"a" * 6)
            (model / "file.bin").write_bytes(b"b" * 4)
            workspace = root / "workspace"

            self.assertEqual(
                prepare_layers(
                    model,
                    workspace,
                    layer_bytes=11,
                    exclude_hf_metadata=False,
                ),
                [11],
            )
            self.assertEqual(
                {
                    json.loads(line)
                    for line in (workspace / "layer-00.txt").read_text().splitlines()
                },
                {".cache/data.bin", ".cache/huggingface/metadata", "file.bin"},
            )

    def test_default_hf_metadata_exclusion_does_not_exclude_other_cache_files(self) -> None:
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            model = root / "model"
            (model / ".cache/huggingface").mkdir(parents=True)
            (model / ".cache/huggingface/metadata").write_text("metadata")
            (model / ".cache/data.bin").write_bytes(b"data")
            (model / "weights.bin").write_bytes(b"weights")
            workspace = root / "workspace"
            prepare_layers(model, workspace)
            self.assertEqual(
                {json.loads(line) for line in (workspace / "layer-00.txt").read_text().splitlines()},
                {".cache/data.bin", "weights.bin"},
            )
            self.assertTrue((model / ".cache/huggingface/metadata").exists())

    def test_rejects_symlinks_and_empty_downloads(self) -> None:
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            model = root / "model"
            model.mkdir()
            with self.assertRaisesRegex(ValueError, "no files"):
                prepare_layers(model, root / "workspace")
            (model / "link").symlink_to(root / "missing")
            with self.assertRaisesRegex(ValueError, "Symlinks"):
                prepare_layers(model, root / "workspace")






if __name__ == "__main__":
    unittest.main()
