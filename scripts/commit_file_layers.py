import argparse
import csv
import io
import json
import os
from pathlib import Path
import re
import shlex
import shutil
import subprocess
import sys
import uuid


def command(*args: str, capture: bool = False) -> str:
    print("Command:", shlex.join(args), flush=True)
    result = subprocess.run(args, check=True, text=True, capture_output=capture)
    if capture:
        print(result.stdout, end="", flush=True)
        if result.stderr:
            print(result.stderr, end="", file=sys.stderr, flush=True)
    return result.stdout.strip() if capture else ""


def mount(source: Path, target: str, readonly: bool = False) -> str:
    output = io.StringIO(newline="")
    csv.writer(output, lineterminator="").writerow(
        ["type=bind", f"src={source}", f"dst={target}"] + (["readonly"] if readonly else [])
    )
    return output.getvalue()


def env_change(name: str, value: str) -> str:
    return f"ENV {name}=" + json.dumps(value, ensure_ascii=False).replace("$", "\\$")


def checked_paths(relative: Path, roots: list[Path]) -> list[Path]:
    if relative.is_absolute() or not relative.parts or ".." in relative.parts:
        raise ValueError(f"Invalid layer path: {relative}")
    paths = [root / relative for root in roots]
    for root, path in zip(roots, paths):
        if path.is_symlink() or not path.resolve().is_relative_to(root):
            raise ValueError(f"Unsafe layer path: {path}")
    return paths


def move_layer(
    manifest: Path, sources: list[Path], destination: Path, cleanup: bool,
) -> None:
    roots = [source.resolve(strict=True) for source in sources]
    entries = []
    for line in manifest.read_text(encoding="utf-8").splitlines():
        name = json.loads(line)
        if not isinstance(name, str):
            raise ValueError("Layer paths must be strings")
        relative = Path(name)
        paths = checked_paths(relative, roots)
        if all(path.is_dir() for path in paths):
            entries.append((relative, True))
        elif all(path.is_file() for path in paths) and all(
            os.path.samefile(paths[0], path) for path in paths[1:]
        ):
            entries.append((relative, False))
        else:
            raise ValueError(f"Source changed since layer preparation: {relative}")

    destination.mkdir(parents=True, exist_ok=True)
    for relative, is_directory in entries:
        paths = checked_paths(relative, roots)
        target = destination / relative
        if not target.resolve().is_relative_to(destination.resolve()):
            raise ValueError(f"Unsafe destination path: {target}")
        if is_directory:
            target.mkdir(parents=True, exist_ok=True)
            print(f"Created directory: {target}", flush=True)
            continue
        if not all(path.is_file() and os.path.samefile(paths[0], path) for path in paths):
            raise ValueError(f"Source changed since layer preparation: {relative}")
        if target.exists() or target.is_symlink():
            raise ValueError(f"Destination already exists: {target}")
        target.parent.mkdir(parents=True, exist_ok=True)
        if cleanup:
            print(f"Moving {paths[0]} -> {target}", flush=True)
            shutil.move(str(paths[0]), str(target))
            print(f"Moved {relative}", flush=True)
            for path in paths[1:]:
                path.unlink()
                print(f"Removed source link: {path}", flush=True)
        else:
            print(f"Copying {paths[0]} -> {target}", flush=True)
            shutil.copy2(paths[0], target)
            print(f"Copied {relative}", flush=True)


def build(args: argparse.Namespace) -> None:
    context = args.context_dir.resolve(strict=True)
    original = args.source_dir.resolve(strict=True)
    filtered = args.filtered_dir.resolve(strict=True)
    sources = [filtered] if original == filtered else [filtered, original]
    manifests = sorted(
        context.glob("layer-*.txt"), key=lambda path: int(path.stem.removeprefix("layer-"))
    )
    if not manifests or any(
        manifest.name != f"layer-{index:02d}.txt"
        for index, manifest in enumerate(manifests)
    ):
        raise ValueError("Prepared layer manifests must be contiguous")
    state_path = context.parent / ".commit-build.json"
    if state_path.exists() or state_path.is_symlink():
        raise ValueError(f"Unfinished commit build: {state_path}")

    destination = Path(args.destination)
    if (
        not destination.is_absolute() or destination == Path("/") or ".." in destination.parts
        or destination == Path("/layer-builder") or Path("/layer-builder") in destination.parents
        or any(ord(char) < 32 for char in args.destination)
    ):
        raise ValueError("Destination must be an absolute non-root directory outside /layer-builder")
    destination = str(destination)
    parts = Path(destination).parts
    if "hf_hub" in parts and parts[-1] == "hf_hub":
        raise ValueError("An hf_hub destination must include a model identifier")
    partitions = (
        [manifests[i:i + args.layers_per_image] for i in range(0, len(manifests), args.layers_per_image)]
        if args.partition else [manifests]
    )
    output_image = args.image
    if "@" in output_image:
        raise ValueError("Output image must use a tag, not a digest")
    image_path, separator, tag = output_image.rpartition(":")
    if not separator or "/" in tag:
        image_path, tag = output_image, "latest"
    components = image_path.split("/")
    if len(components) > 1 and (":" in components[0] or "." in components[0] or components[0] == "localhost"):
        registry = components.pop(0)
        if not re.fullmatch(r"(?:[a-zA-Z0-9.-]+|\[[0-9a-fA-F:]+\])(?::[0-9]+)?", registry):
            raise ValueError("Invalid output registry")
    if (
        not image_path or len(image_path) > 255
        or any(not re.fullmatch(r"[a-z0-9]+(?:(?:[._]|__|-+)[a-z0-9]+)*", part)
               for part in components)
        or not re.fullmatch(r"[A-Za-z0-9_][A-Za-z0-9_.-]{0,127}", tag)
    ):
        raise ValueError("Invalid output image name or tag")
    if args.partition:
        if ":" not in output_image.rsplit("/", 1)[-1]:
            output_image += ":latest"
        if len(tag) + len(f".{len(partitions) - 1:02d}") > 128:
            raise ValueError("Invalid partitioned image tag")
    state = {"image": output_image, "base": "python:3.10", "container": None, "layer": None}

    def save_state() -> None:
        temporary = state_path.with_suffix(".json.tmp")
        temporary.write_text(json.dumps(state, indent=2) + "\n", encoding="utf-8")
        temporary.replace(state_path)

    save_state()
    completed = False
    try:
        script = Path(__file__).resolve(strict=True)
        nonce = uuid.uuid4().hex
        sentinel = context.parent / ".host-check"
        sentinel.write_text(nonce, encoding="utf-8")
        for part, selected in enumerate(partitions):
            current_image = "python:3.10"
            image = f"{output_image}.{part:02d}" if args.partition else output_image
            state.update(image=image, base=current_image, container=None, layer=None)
            save_state()
            for manifest in selected:
                index = int(manifest.stem.removeprefix("layer-"))
                current_image = commit_layer(
                    args, state, save_state, current_image, manifest, context,
                    sources, destination, script, sentinel, nonce,
                )
                report_build_usage(sources[0], context)
            command("docker", "tag", current_image, image)
            if args.push == "true":
                command("docker", "push", image)
                report_build_usage(sources[0], context)
            print(f"Image: {image}\nData directory: {destination}\nModel-data layers: {len(selected)}", flush=True)
            if summary := os.environ.get("GITHUB_STEP_SUMMARY"):
                with Path(summary).open("a", encoding="utf-8") as stream:
                    stream.write(
                        f"### Model Image\n- Image: `{image}`\n- Data directory: `{destination}`\n"
                        f"- Model-data layers: {len(selected)}\n"
                    )
        sentinel.unlink()
        state_path.unlink()
        completed = True
    finally:
        if not completed:
            print(
                f"Build interrupted. Recovery state: {state_path}. "
                "Committed image IDs and the current container are retained; "
                "source files already moved may need recovery or redownload.",
                file=sys.stderr, flush=True,
            )


def commit_layer(
    args: argparse.Namespace, state: dict, save_state, current_image: str, manifest: Path,
    context: Path, sources: list[Path], destination: str, script: Path, sentinel: Path,
    nonce: str,
) -> str:
    index = int(manifest.stem.removeprefix("layer-"))
    name = f"model-layer-{uuid.uuid4().hex}"
    state.update(base=current_image, container=name, layer=index)
    save_state()
    print(f"\nBuilding layer {index:02d} from {manifest}", flush=True)
    print(manifest.read_text(encoding="utf-8"), end="", flush=True)
    command(
        "docker", "create", "--name", name, "--network", "none",
        *(item for i, source in enumerate(sources)
          for item in ("--mount", mount(source, f"/layer-builder/source-{i}", readonly=not args.cleanup))),
        "--mount", mount(manifest, "/layer-builder/manifest", readonly=True),
        "--mount", mount(script, "/layer-builder/worker.py", readonly=True),
        "--mount", mount(sentinel, "/layer-builder/host-check", readonly=True),
        "--entrypoint", "python", current_image, "-u", "/layer-builder/worker.py",
        "worker", "--destination", destination, "--host-check", nonce,
        "--source-count", str(len(sources)), "--cleanup", str(args.cleanup).lower(),
    )
    command("docker", "start", "--attach", name)
    cmd = json.dumps(["sh", "-c", 'echo \'Model image ready.\' && ls -la "${MODEL_DIR}"'])
    metadata = ["--change", env_change("MODEL_DIR", destination)]
    parts = Path(destination).parts
    if "hf_hub" in parts:
        model = "/".join(parts[parts.index("hf_hub") + 1:])
        if not model:
            raise ValueError("An hf_hub destination must include a model identifier")
        metadata += ["--change", env_change("HF_MODEL", model)]
    if args.gdrive:
        for key in ("FILE_ID", "FILE_NAME", "IS_FOLDER"):
            metadata += ["--change", env_change(key, os.environ["GDRIVE_" + key])]
    output = command(
        "docker", "commit", "--no-pause", "--change", "ENTRYPOINT []", *metadata,
        "--change", f"CMD {cmd}", name, capture=True,
    )
    lines = output.splitlines()
    if not lines or not re.fullmatch(r"sha256:[0-9a-f]{64}", lines[-1]):
        raise ValueError("Docker commit did not return an image ID")
    current_image = lines[-1]
    state.update(base=current_image)
    save_state()
    command("docker", "rm", name)
    state.update(container=None)
    save_state()
    if args.cleanup:
        manifest.unlink()
    return current_image


def report_build_usage(model_dir: Path, context_dir: Path) -> None:
    print("\nDisk usage after model layer build step", flush=True)
    command("df", "-h", str(model_dir), str(context_dir))
    print("Model source size:", flush=True)
    command("du", "-sh", str(model_dir))
    print("Build context size:", flush=True)
    command("du", "-sh", str(context_dir))


def main() -> None:
    parser = argparse.ArgumentParser(description="Build file layers with host mounts and Docker commits.")
    subparsers = parser.add_subparsers(dest="operation")
    worker = subparsers.add_parser("worker")
    worker.add_argument("--destination", type=Path, required=True)
    worker.add_argument("--host-check", required=True)
    worker.add_argument("--source-count", type=int, required=True)
    worker.add_argument("--cleanup", choices=("true", "false"), required=True)
    parser.add_argument("--source-dir", type=Path)
    parser.add_argument("--filtered-dir", type=Path)
    parser.add_argument("--context-dir", type=Path)
    parser.add_argument("--destination")
    parser.add_argument("--image")
    parser.add_argument("--push", choices=("true", "false"))
    parser.add_argument("--cleanup", action="store_true")
    parser.add_argument("--partition", action="store_true")
    parser.add_argument("--layers-per-image", type=int, default=3)
    parser.add_argument("--gdrive", action="store_true")
    args = parser.parse_args()
    if args.operation == "worker":
        if Path("/layer-builder/host-check").read_text(encoding="utf-8") != args.host_check:
            raise ValueError("Docker daemon does not see this build's host files")
        move_layer(
            Path("/layer-builder/manifest"),
            [Path(f"/layer-builder/source-{i}") for i in range(args.source_count)],
            args.destination, args.cleanup == "true",
        )
    else:
        if any(value is None for value in (
            args.source_dir, args.filtered_dir, args.context_dir, args.destination, args.image, args.push,
        )):
            parser.error("build requires --source-dir, --filtered-dir, --context-dir, --destination, --image and --push")
        if args.layers_per_image <= 0:
            parser.error("--layers-per-image must be positive")
        build(args)


if __name__ == "__main__":
    main()
