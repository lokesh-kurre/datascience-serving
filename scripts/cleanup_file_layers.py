import argparse
import json
import os
from pathlib import Path
import shutil

from create_layered_dockerfile import select_manifests


def cleanup_layers(
    source_dir: Path,
    context_dir: Path,
    first_layer: int = 0,
    layer_count: int | None = None,
) -> int:
    source_dir = source_dir.resolve(strict=True)
    context_dir = context_dir.resolve(strict=True)
    if source_dir == context_dir or source_dir in context_dir.parents:
        raise ValueError("Layer context must be outside the source directory")
    manifests = select_manifests(context_dir, first_layer, layer_count)
    files: list[Path] = []
    directories: set[Path] = set()
    layers: list[Path] = []
    for manifest in manifests:
        index = int(manifest.stem.removeprefix("layer-"))
        layer_dir = context_dir / f"layers/{index:04d}"
        if layer_dir.is_symlink() or not layer_dir.is_dir():
            raise ValueError(f"Invalid staged layer directory: {layer_dir}")
        layers.append(layer_dir)
        for line in manifest.read_text(encoding="utf-8").splitlines():
            name = json.loads(line)
            if not isinstance(name, str):
                raise ValueError("Layer paths must be strings")
            relative = Path(name)
            if relative.is_absolute() or ".." in relative.parts:
                raise ValueError(f"Invalid relative layer path: {name}")
            source = source_dir / relative
            staged = layer_dir / relative
            if source.is_symlink() or not source.resolve().is_relative_to(source_dir):
                raise ValueError(f"Unsafe source path for cleanup: {source}")
            if staged.is_symlink() or not staged.resolve().is_relative_to(layer_dir):
                raise ValueError(f"Unsafe staged path for cleanup: {staged}")
            if source.is_dir() and staged.is_dir():
                directories.add(source)
            elif source.is_file() and staged.is_file() and os.path.samefile(source, staged):
                files.append(source)
                directories.update(
                    parent for parent in source.parents
                    if parent != source_dir and parent.is_relative_to(source_dir)
                )
            else:
                raise ValueError(f"Source changed since layer preparation: {source}")
    for source in files:
        source.unlink()
    for directory in sorted(directories, key=lambda path: len(path.parts), reverse=True):
        if directory != source_dir and directory.is_dir() and not any(directory.iterdir()):
            directory.rmdir()
    for layer_dir, manifest in zip(layers, manifests):
        shutil.rmtree(layer_dir)
        manifest.unlink()
    return len(files)


def main() -> None:
    parser = argparse.ArgumentParser(description="Remove successfully built local layers.")
    parser.add_argument("--source-dir", type=Path, required=True)
    parser.add_argument("--context-dir", type=Path, required=True)
    parser.add_argument("--first-layer", type=int, default=0)
    parser.add_argument("--layer-count", type=int)
    args = parser.parse_args()
    count = cleanup_layers(
        args.source_dir, args.context_dir, args.first_layer, args.layer_count
    )
    print(f"Removed {count} local source files and their staged layer copies.")


if __name__ == "__main__":
    main()
