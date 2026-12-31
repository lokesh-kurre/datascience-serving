import argparse
import json
from pathlib import Path, PurePosixPath


def create_dockerfile(context_dir: Path, destination_dir: str) -> None:
    destination = PurePosixPath(destination_dir)
    if (
        not destination.is_absolute()
        or destination == PurePosixPath("/")
        or ".." in destination.parts
        or any(ord(character) < 32 for character in destination_dir)
    ):
        raise ValueError("Destination must be an absolute non-root directory")
    manifests = sorted(
        context_dir.glob("layer-*.txt"),
        key=lambda path: int(path.stem.removeprefix("layer-")),
    )
    if not manifests:
        raise ValueError("No prepared layer manifests found")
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
    for index, manifest in enumerate(manifests):
        layer_name = f"layers/{index:04d}"
        if manifest.name != f"layer-{index:02d}.txt":
            raise ValueError("Layer manifests must be numbered contiguously from zero")
        if not (context_dir / layer_name).is_dir():
            raise ValueError(f"Missing prepared layer directory: {layer_name}")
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
    (context_dir / ".dockerignore").write_text("Dockerfile\n.dockerignore\n")


def main() -> None:
    parser = argparse.ArgumentParser(description="Create an image from prepared layers.")
    parser.add_argument("--context-dir", type=Path, required=True)
    parser.add_argument("--destination-dir", required=True)
    args = parser.parse_args()
    create_dockerfile(args.context_dir, args.destination_dir)


if __name__ == "__main__":
    main()
