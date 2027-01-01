import json
from pathlib import Path
import tempfile
import unittest

from prepare_file_layers import LAYER_BYTES, prepare_layers


class PrepareLayersTests(unittest.TestCase):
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
            context = root / "context"
            sizes = prepare_layers(model, context, layer_bytes=10)

            self.assertEqual(sizes, [10, 10])
            manifests = sorted(context.glob("layer-*.txt"))
            self.assertEqual(
                [path.name for path in manifests], ["layer-00.txt", "layer-01.txt"]
            )
            for manifest in manifests:
                listed = [json.loads(line) for line in manifest.read_text().splitlines()]
                self.assertEqual(len(listed), len(set(listed)))
                self.assertTrue(all((model / name).exists() for name in listed))
            self.assertEqual(
                {path.name for path in context.iterdir()},
                {"layer-00.txt", "layer-01.txt"},
            )
            self.assertIn(
                "empty",
                [json.loads(line) for line in manifests[0].read_text().splitlines()],
            )
            self.assertFalse((context / "Dockerfile").exists())

    def test_default_limit_at_twenty_gb_and_oversized_file_rejection(self) -> None:
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            model = root / "model"
            model.mkdir()
            shard = model / "weights.bin"
            # Sparse files exercise the real threshold without allocating 20 GB.
            with shard.open("wb") as stream:
                stream.truncate(LAYER_BYTES)
            self.assertEqual(
                prepare_layers(model, root / "valid"), [LAYER_BYTES]
            )
            with shard.open("r+b") as stream:
                stream.truncate(LAYER_BYTES + 1)
            with self.assertRaisesRegex(ValueError, "exceeding.*layer limit"):
                prepare_layers(model, root / "invalid")
            self.assertFalse((root / "invalid").exists())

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
                prepare_layers(model, root / "valid", layer_bytes=limit), [limit, 2]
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
            context = root / "context"

            self.assertEqual(
                prepare_layers(
                    model,
                    context,
                    layer_bytes=11,
                ),
                [11],
            )
            self.assertEqual(
                {
                    json.loads(line)
                    for line in (context / "layer-00.txt").read_text().splitlines()
                },
                {".cache/data.bin", ".cache/huggingface/metadata", "file.bin"},
            )

    def test_hf_metadata_exclusion_does_not_exclude_other_cache_files(self) -> None:
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            model = root / "model"
            (model / ".cache/huggingface").mkdir(parents=True)
            (model / ".cache/huggingface/metadata").write_text("metadata")
            (model / ".cache/data.bin").write_bytes(b"data")
            (model / "weights.bin").write_bytes(b"weights")
            context = root / "context"
            prepare_layers(model, context, exclude_hf_metadata=True)
            self.assertEqual(
                {json.loads(line) for line in (context / "layer-00.txt").read_text().splitlines()},
                {".cache/data.bin", "weights.bin"},
            )
            self.assertTrue((model / ".cache/huggingface/metadata").exists())

    def test_rejects_symlinks_and_empty_downloads(self) -> None:
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            model = root / "model"
            model.mkdir()
            with self.assertRaisesRegex(ValueError, "no files"):
                prepare_layers(model, root / "context")
            (model / "link").symlink_to(root / "missing")
            with self.assertRaisesRegex(ValueError, "Symlinks"):
                prepare_layers(model, root / "context")






if __name__ == "__main__":
    unittest.main()
