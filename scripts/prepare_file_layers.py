import argparse
import json
import os
from pathlib import Path
import re


LAYER_BYTES = 10_000_000_000


def raise_walk_error(error: OSError) -> None:
    raise error


def natural_path_key(path: Path) -> tuple[str | int, ...]:
    return tuple(
        int(part) if index % 2 else part
        for index, part in enumerate(re.split(r"([0-9]+)", path.as_posix()))
    )


def prepare_layers(
    source_dir: Path,
    workspace_dir: Path,
    layer_bytes: int = LAYER_BYTES,
    exclude_hf_metadata: bool = True,
    owned_workspace: bool = False,
) -> list[int]:
    if layer_bytes <= 0:
        raise ValueError("Layer size must be positive")
    source_dir = source_dir.resolve(strict=True)
    workspace_dir = workspace_dir.resolve()
    if workspace_dir == source_dir or source_dir in workspace_dir.parents:
        raise ValueError("Build workspace must be outside the source directory")

    files: list[tuple[Path, int]] = []
    empty_dirs: list[Path] = []
    for root, dirs, names in os.walk(source_dir, onerror=raise_walk_error):
        root_path = Path(root)
        if exclude_hf_metadata and root_path == source_dir / ".cache":
            dirs[:] = [name for name in dirs if name != "huggingface"]
            names = [name for name in names if name != "huggingface"]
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
    for path, size in sorted(files, key=lambda item: (natural_path_key(item[0]), item[0])):
        for index, total in enumerate(sizes):
            if total + size <= layer_bytes:
                break
        else:
            index = len(batches)
            batches.append([])
            sizes.append(0)
        batches[index].append(path)
        sizes[index] += size

    if owned_workspace:
        marker = workspace_dir / ".layered-image-workspace"
        if (
            marker.is_symlink() or not marker.is_file()
            or marker.read_text() != "layered-image-workspace\n"
            or set(workspace_dir.iterdir()) != {marker}
        ):
            raise ValueError(f"Build workspace must be owned and empty: {workspace_dir}")
    else:
        workspace_dir.mkdir(parents=True, exist_ok=False)
    for index, batch in enumerate(batches):
        manifest_name = f"layer-{index:02d}.txt"
        paths = batch + (empty_dirs if index == 0 else [])
        (workspace_dir / manifest_name).write_text(
            "".join(json.dumps(path.as_posix()) + "\n" for path in paths),
            encoding="utf-8",
        )
        print(
            f"{manifest_name}: {len(batch)} files, "
            f"approximately {sizes[index] / 1_000_000_000:.3f} GB ({sizes[index]} bytes)"
        )
    return sizes


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Prepare intermediate file layers (10 GB of file data per layer by default)."
    )
    parser.add_argument("--source-dir", type=Path, required=True)
    parser.add_argument("--workspace-dir", type=Path, required=True)
    parser.add_argument("--layer-bytes", type=int, default=LAYER_BYTES)
    parser.add_argument("--exclude-hf-metadata", action="store_true")
    parser.add_argument("--owned-workspace", action="store_true")
    args = parser.parse_args()
    prepare_layers(
        args.source_dir, args.workspace_dir, args.layer_bytes,
        args.exclude_hf_metadata, args.owned_workspace,
    )


if __name__ == "__main__":
    main()
