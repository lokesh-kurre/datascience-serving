import argparse
import json
from pathlib import Path, PurePosixPath


def select_manifests(
    context_dir: Path, first_layer: int = 0, layer_count: int | None = None
) -> list[Path]:
    if first_layer < 0 or (layer_count is not None and layer_count <= 0):
        raise ValueError("Layer range must have a nonnegative start and positive count")
    manifests = sorted(
        (
            path for path in context_dir.glob("layer-*.txt")
            if int(path.stem.removeprefix("layer-")) >= first_layer
        ),
        key=lambda path: int(path.stem.removeprefix("layer-")),
    )
    if layer_count is not None:
        manifests = manifests[:layer_count]
        if len(manifests) != layer_count:
            raise ValueError("Requested layer range exceeds the prepared layers")
    if not manifests:
        raise ValueError("No prepared layer manifests found")
    for index, manifest in enumerate(manifests, first_layer):
        if manifest.name != f"layer-{index:02d}.txt":
            raise ValueError("Selected layer manifests must be contiguous")
        if not (context_dir / f"layers/{index:04d}").is_dir():
            raise ValueError(f"Missing prepared layer directory: layers/{index:04d}")
    return manifests


def create_dockerfile(
    context_dir: Path,
    destination_dir: str,
    first_layer: int = 0,
    layer_count: int | None = None,
) -> None:
    destination = PurePosixPath(destination_dir)
    if (
        not destination.is_absolute()
        or destination == PurePosixPath("/")
        or ".." in destination.parts
        or any(ord(character) < 32 for character in destination_dir)
    ):
        raise ValueError("Destination must be an absolute non-root directory")
    manifests = select_manifests(context_dir, first_layer, layer_count)
    dockerfile = [
        "# syntax=docker/dockerfile:1.7",
        "FROM python:3.10",
        "ENV MODEL_DIR=" + json.dumps(str(destination)).replace("$", "\\$"),
    ]
    if "hf_hub" in destination.parts:
        model_parts = destination.parts[destination.parts.index("hf_hub") + 1 :]
        if not model_parts:
            raise ValueError("An hf_hub destination must include a model identifier")
        hf_model = "/".join(model_parts)
        dockerfile.append("ENV HF_MODEL=" + json.dumps(hf_model).replace("$", "\\$"))
    ignore_patterns = ["*", "!layers/"]
    for index, manifest in enumerate(manifests, first_layer):
        layer_name = f"layers/{index:04d}"
        ignore_patterns.extend(
            [f"!{manifest.name}", f"!{layer_name}/", f"!{layer_name}/**"]
        )
        dockerfile.append(
            f"RUN --mount=type=bind,source={layer_name},target=/layer "
            f"--mount=type=bind,source={manifest.name},target=/layer.txt "
            "python - <<'PY'\n"
            "import json, os, shutil\n"
            "from pathlib import Path\n"
            'destination = Path(os.environ["MODEL_DIR"])\n'
            "destination.mkdir(parents=True, exist_ok=True)\n"
            'for line in Path("/layer.txt").read_text(encoding="utf-8").splitlines():\n'
            "    relative = Path(json.loads(line))\n"
            '    if relative.is_absolute() or ".." in relative.parts:\n'
            '        raise ValueError(f"Invalid relative layer path: {relative}")\n'
            '    source = Path("/layer") / relative\n'
            "    target = destination / relative\n"
            "    if source.is_dir():\n"
            "        target.mkdir(parents=True, exist_ok=True)\n"
            "    else:\n"
            "        target.parent.mkdir(parents=True, exist_ok=True)\n"
            "        shutil.copy2(source, target)\n"
            "PY"
        )
    dockerfile.append(
        'CMD ["sh", "-c", "echo \'Model image ready.\' '
        '&& ls -la \\"${MODEL_DIR}\\""]'
    )
    (context_dir / "Dockerfile").write_text("\n".join(dockerfile) + "\n")
    (context_dir / ".dockerignore").write_text("\n".join(ignore_patterns) + "\n")


def main() -> None:
    parser = argparse.ArgumentParser(description="Create an image from prepared layers.")
    parser.add_argument("--context-dir", type=Path, required=True)
    parser.add_argument("--destination-dir", required=True)
    parser.add_argument("--first-layer", type=int, default=0)
    parser.add_argument("--layer-count", type=int)
    args = parser.parse_args()
    create_dockerfile(
        args.context_dir, args.destination_dir, args.first_layer, args.layer_count
    )


if __name__ == "__main__":
    main()
