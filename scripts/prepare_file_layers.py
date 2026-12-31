import argparse
import json
import os
from pathlib import Path


LAYER_BYTES = 20_000_000_000


def raise_walk_error(error: OSError) -> None:
    raise error


def prepare_layers(
    source_dir: Path,
    context_dir: Path,
    layer_bytes: int = LAYER_BYTES,
) -> list[int]:
    if layer_bytes <= 0:
        raise ValueError("Layer size must be positive")
    source_dir = source_dir.resolve(strict=True)
    context_dir = context_dir.resolve()
    if context_dir == source_dir or source_dir in context_dir.parents:
        raise ValueError("Build context must be outside the source directory")

    files: list[tuple[Path, int]] = []
    empty_dirs: list[Path] = []
    for root, dirs, names in os.walk(source_dir, onerror=raise_walk_error):
        root_path = Path(root)
        dirs.sort()
        names.sort()
        for name in dirs + names:
            path = root_path / name
            if path.is_symlink():
                raise ValueError(f"Symlinks are not supported in the source: {path}")
        if not dirs and not names:
            empty_dirs.append(root_path.relative_to(source_dir))
        for name in names:
            path = root_path / name
            if not path.is_file():
                raise ValueError(f"Not a regular source file: {path}")
            size = path.stat().st_size
            if size > layer_bytes:
                raise ValueError(
                    f"{path} is {size} bytes, exceeding the {layer_bytes}-byte layer "
                    "limit. Use smaller source files; reconstructing "
                    "a split file in the image would create an oversized layer."
                )
            files.append((path.relative_to(source_dir), size))
    if not files:
        raise ValueError("The source directory contains no files")

    batches: list[list[Path]] = []
    sizes: list[int] = []
    for path, size in sorted(files, key=lambda item: (-item[1], item[0])):
        for index, total in enumerate(sizes):
            if total + size <= layer_bytes:
                break
        else:
            index = len(batches)
            batches.append([])
            sizes.append(0)
        batches[index].append(path)
        sizes[index] += size

    context_dir.mkdir(parents=True, exist_ok=False)
    for index, batch in enumerate(batches):
        layer_name = f"layers/{index:04d}"
        layer_dir = context_dir / layer_name
        layer_dir.mkdir(parents=True)
        for path in batch:
            target = layer_dir / path
            target.parent.mkdir(parents=True, exist_ok=True)
            # Keep staging on the download filesystem to avoid a second payload copy.
            os.link(source_dir / path, target)
        if index == 0:
            for path in empty_dirs:
                (layer_dir / path).mkdir(parents=True, exist_ok=True)
        manifest_name = f"layer-{index:02d}.txt"
        paths = batch + (empty_dirs if index == 0 else [])
        (context_dir / manifest_name).write_text(
            "".join(json.dumps(path.as_posix()) + "\n" for path in paths),
            encoding="utf-8",
        )
        print(f"{manifest_name}: {len(batch)} files, {sizes[index]} bytes")
    return sizes


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Prepare intermediate file layers (20 GB of file data per layer by default)."
    )
    parser.add_argument("--source-dir", type=Path, required=True)
    parser.add_argument("--context-dir", type=Path, required=True)
    parser.add_argument("--layer-bytes", type=int, default=LAYER_BYTES)
    args = parser.parse_args()
    prepare_layers(args.source_dir, args.context_dir, args.layer_bytes)


if __name__ == "__main__":
    main()
