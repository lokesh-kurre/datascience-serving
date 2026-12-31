import json
import os
from pathlib import Path
import tempfile
import unittest

from prepare_file_layers import LAYER_BYTES, prepare_layers
from create_layered_dockerfile import create_dockerfile
from cleanup_file_layers import cleanup_layers


class PrepareLayersTests(unittest.TestCase):
    def test_batches_preserve_files_without_duplicate_staging(self) -> None:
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
            staged = {}
            manifests = sorted(context.glob("layer-*.txt"))
            self.assertEqual(
                [path.name for path in manifests], ["layer-00.txt", "layer-01.txt"]
            )
            for index, manifest in enumerate(manifests):
                layer = context / f"layers/{index:04d}"
                listed = [json.loads(line) for line in manifest.read_text().splitlines()]
                self.assertEqual(len(listed), len(set(listed)))
                self.assertEqual(
                    {
                        path.relative_to(layer).as_posix()
                        for path in layer.rglob("*")
                        if path.is_file()
                    },
                    {name for name in listed if (layer / name).is_file()},
                )
                for name in listed:
                    path = layer / name
                    if path.is_file():
                        self.assertNotIn(name, staged)
                        staged[name] = path.read_bytes()
                        self.assertEqual(path.stat().st_ino, (model / name).stat().st_ino)
            self.assertEqual(staged, contents)
            self.assertTrue((context / "layers/0000/empty").is_dir())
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

    def test_grouping_preserves_cache_files(self) -> None:
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            model = root / "model"
            (model / ".cache").mkdir(parents=True)
            (model / ".cache/data.bin").write_bytes(b"a" * 6)
            (model / "file.bin").write_bytes(b"b" * 4)
            context = root / "context"

            self.assertEqual(
                prepare_layers(
                    model,
                    context,
                    layer_bytes=10,
                ),
                [10],
            )
            self.assertEqual(
                {
                    json.loads(line)
                    for line in (context / "layer-00.txt").read_text().splitlines()
                },
                {".cache/data.bin", "file.bin"},
            )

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


class CreateDockerfileTests(unittest.TestCase):
    def test_explicit_destinations_and_hf_model_metadata(self) -> None:
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            source = root / "source"
            source.mkdir()
            (source / "a.bin").write_bytes(b"a" * 6)
            (source / "b.bin").write_bytes(b"b" * 6)
            context = root / "context"
            prepare_layers(source, context, layer_bytes=10)
            for destination in ["/data", "/hf_hub/owner/model"]:
                with self.subTest(destination=destination):
                    create_dockerfile(context, destination)
                    dockerfile = (context / "Dockerfile").read_text()
                    self.assertIn(f'ENV MODEL_DIR="{destination}"', dockerfile)
                    self.assertEqual(dockerfile.count("RUN --mount=type=bind"), 2)
                    self.assertIn("source=layer-00.txt,target=/layer.txt", dockerfile)
                    self.assertIn("source=layer-01.txt,target=/layer.txt", dockerfile)
                    self.assertIn("from=layer_00,source=.,target=/layer", dockerfile)
                    self.assertIn("from=layer_01,source=.,target=/layer", dockerfile)
                    self.assertEqual(
                        (context / ".dockerignore").read_text().splitlines(),
                        ["*", "!layer-00.txt", "!layer-01.txt"],
                    )
                    self.assertNotIn("MODEL_TAG", dockerfile)
                    if "hf_hub" in destination:
                        self.assertIn('ENV HF_MODEL="owner/model"', dockerfile)
                    else:
                        self.assertNotIn("HF_MODEL", dockerfile)

    def test_invalid_destinations_and_missing_layers_fail(self) -> None:
        with tempfile.TemporaryDirectory() as temp:
            context = Path(temp)
            for destination in ["/", "relative", "/data/../other"]:
                with self.subTest(destination=destination):
                    with self.assertRaisesRegex(ValueError, "absolute non-root"):
                        create_dockerfile(context, destination)
            with self.assertRaisesRegex(ValueError, "No prepared layer"):
                create_dockerfile(context, "/data")
            self.assertFalse((context / "Dockerfile").exists())

    def test_selected_ranges_work_after_previous_parts_are_cleaned(self) -> None:
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            source = root / "source"
            source.mkdir()
            for index in range(5):
                (source / f"shard-{index}.bin").write_bytes(b"x" * 6)
            context = root / "context"
            prepare_layers(source, context, layer_bytes=10)
            cleanup_layers(source, context, first_layer=0, layer_count=3)
            create_dockerfile(context, "/data", first_layer=3, layer_count=2)
            dockerfile = (context / "Dockerfile").read_text()
            self.assertEqual(dockerfile.count("RUN --mount=type=bind"), 2)
            self.assertIn("source=layer-03.txt,target=/layer.txt", dockerfile)
            self.assertNotIn("source=layer-00.txt", dockerfile)
            ignore = (context / ".dockerignore").read_text()
            self.assertIn("!layer-03.txt", ignore)
            self.assertNotIn("!layers/", ignore)
            self.assertIn("from=layer_03,source=.,target=/layer", dockerfile)
            self.assertNotIn("from=layer_00,", dockerfile)
            cleanup_layers(source, context, first_layer=3, layer_count=2)
            self.assertEqual(list(source.iterdir()), [])

    def test_invalid_and_gapped_partition_ranges_fail_before_generation(self) -> None:
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            source = root / "source"
            source.mkdir()
            for index in range(2):
                (source / f"shard-{index}.bin").write_bytes(b"x" * 6)
            context = root / "context"
            prepare_layers(source, context, layer_bytes=10)
            for first, count in [(-1, 1), (0, 0), (0, 3), (2, 1)]:
                with self.subTest(first_layer=first, layer_count=count):
                    with self.assertRaises(ValueError):
                        create_dockerfile(context, "/data", first, count)
            (context / "layer-01.txt").rename(context / "layer-02.txt")
            with self.assertRaisesRegex(ValueError, "contiguous"):
                create_dockerfile(context, "/data", first_layer=0, layer_count=2)
            self.assertFalse((context / "Dockerfile").exists())


class CleanupLayerTests(unittest.TestCase):
    def test_cleanup_validates_and_removes_filtered_hard_links_per_partition(self) -> None:
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            source, filtered, context = root / "source", root / "filtered", root / "context"
            source.mkdir()
            filtered.mkdir()
            for name in ("a.bin", "b.bin", "c.bin"):
                (source / name).write_bytes(b"x" * 6)
                os.link(source / name, filtered / name)
            prepare_layers(filtered, context, layer_bytes=10)
            self.assertEqual(
                cleanup_layers(
                    source, context, first_layer=0, layer_count=1,
                    additional_source_dir=filtered,
                ),
                1,
            )
            self.assertFalse((source / "a.bin").exists())
            self.assertFalse((filtered / "a.bin").exists())
            self.assertFalse((context / "layers/0000").exists())
            (filtered / "b.bin").unlink()
            (filtered / "b.bin").write_bytes(b"replacement")
            with self.assertRaisesRegex(ValueError, "Source changed"):
                cleanup_layers(
                    source, context, first_layer=1, layer_count=2,
                    additional_source_dir=filtered,
                )
            for name in ("b.bin", "c.bin"):
                self.assertTrue((source / name).exists())
                self.assertTrue((filtered / name).exists())
            self.assertEqual(len(list(context.glob("layer-*.txt"))), 2)

    def test_cleanup_removes_only_built_sources_and_staging(self) -> None:
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            source = root / "source"
            (source / "nested").mkdir(parents=True)
            (source / "nested/a.bin").write_bytes(b"a" * 6)
            (source / "b.bin").write_bytes(b"b" * 6)
            context = root / "context"
            prepare_layers(source, context, layer_bytes=10)
            (source / "not-in-image.txt").write_text("retain")
            self.assertEqual(cleanup_layers(source, context), 2)
            self.assertEqual(
                [path.name for path in source.iterdir()], ["not-in-image.txt"]
            )
            self.assertEqual(list(context.glob("layer-*.txt")), [])
            self.assertEqual(list((context / "layers").iterdir()), [])

    def test_replaced_source_blocks_cleanup_before_any_deletion(self) -> None:
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            source = root / "source"
            source.mkdir()
            (source / "a.bin").write_bytes(b"a" * 6)
            (source / "b.bin").write_bytes(b"b" * 6)
            context = root / "context"
            prepare_layers(source, context, layer_bytes=10)
            (source / "a.bin").unlink()
            (source / "a.bin").write_bytes(b"replacement")
            with self.assertRaisesRegex(ValueError, "Source changed"):
                cleanup_layers(source, context)
            self.assertEqual((source / "a.bin").read_bytes(), b"replacement")
            self.assertTrue((source / "b.bin").exists())
            self.assertEqual(len(list(context.glob("layer-*.txt"))), 2)


if __name__ == "__main__":
    unittest.main()
