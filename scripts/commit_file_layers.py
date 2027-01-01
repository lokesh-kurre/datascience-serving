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


def checked_path(relative: Path, root: Path) -> Path:
    if relative.is_absolute() or not relative.parts or ".." in relative.parts:
        raise ValueError(f"Invalid layer path: {relative}")
    path = root / relative
    if path.is_symlink() or not path.resolve().is_relative_to(root):
        raise ValueError(f"Unsafe layer path: {path}")
    return path


def move_layer(
    manifest: Path, source: Path, destination: Path, cleanup: bool,
) -> None:
    root = source.resolve(strict=True)
    entries = []
    for line in manifest.read_text(encoding="utf-8").splitlines():
        name = json.loads(line)
        if not isinstance(name, str):
            raise ValueError("Layer paths must be strings")
        relative = Path(name)
        path = checked_path(relative, root)
        if path.is_dir():
            entries.append((relative, True))
        elif path.is_file():
            entries.append((relative, False))
        else:
            raise ValueError(f"Source changed since layer preparation: {relative}")

    destination.mkdir(parents=True, exist_ok=True)
    for relative, is_directory in entries:
        path = checked_path(relative, root)
        target = destination / relative
        if not target.resolve().is_relative_to(destination.resolve()):
            raise ValueError(f"Unsafe destination path: {target}")
        if is_directory:
            target.mkdir(parents=True, exist_ok=True)
            print(f"Created directory: {target}", flush=True)
            continue
        if not path.is_file():
            raise ValueError(f"Source changed since layer preparation: {relative}")
        if target.exists() or target.is_symlink():
            raise ValueError(f"Destination already exists: {target}")
        target.parent.mkdir(parents=True, exist_ok=True)
        if cleanup:
            print(f"Moving {path} -> {target}", flush=True)
            shutil.move(str(path), str(target))
            print(f"Moved {relative}", flush=True)
        else:
            print(f"Copying {path} -> {target}", flush=True)
            shutil.copy2(path, target)
            print(f"Copied {relative}", flush=True)


def build(args: argparse.Namespace) -> None:
    workspace = args.workspace_dir.resolve(strict=True)
    original = args.source_dir.resolve(strict=True)
    manifests = sorted(
        workspace.glob("layer-*.txt"), key=lambda path: int(path.stem.removeprefix("layer-"))
    )
    if not manifests or any(
        manifest.name != f"layer-{index:02d}.txt"
        for index, manifest in enumerate(manifests)
    ):
        raise ValueError("Prepared layer manifests must be contiguous")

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
    completed = False
    try:
        script = Path(__file__).resolve(strict=True)
        nonce = uuid.uuid4().hex
        sentinel = workspace / ".host-check"
        sentinel.write_text(nonce, encoding="utf-8")
        for part, selected in enumerate(partitions):
            current_image = "python:3.10"
            image = f"{output_image}.{part:02d}" if args.partition else output_image
            for index, manifest in enumerate(selected):
                current_image = commit_layer(
                    args, current_image, manifest, workspace,
                    original, destination, script, sentinel, nonce, index == len(selected) - 1,
                )
                report_build_usage(original, workspace)
            command("docker", "tag", current_image, image)
            if args.push == "true":
                command("docker", "push", image)
                if args.partition:
                    command("docker", "rmi", image)
                    command("docker", "image", "prune", "-f")
                report_build_usage(original, workspace)
            print(f"Image: {image}\nData directory: {destination}\nModel-data layers: {len(selected)}", flush=True)
            if summary := os.environ.get("GITHUB_STEP_SUMMARY"):
                with Path(summary).open("a", encoding="utf-8") as stream:
                    heading = f"Model Image Partition {part:02d}" if args.partition else "Model Image"
                    stream.write(
                        f"### {heading}\n- Image: `{image}`\n- Data directory: `{destination}`\n"
                        f"- Model-data layers: {len(selected)}\n"
                    )
        sentinel.unlink()
        completed = True
    finally:
        if not completed:
            print(
                "Build interrupted. Containers and intermediate images may be retained; "
                "source files already moved are not restored automatically.",
                file=sys.stderr, flush=True,
            )


def commit_layer(
    args: argparse.Namespace, current_image: str, manifest: Path,
    workspace: Path, source: Path, destination: str, script: Path, sentinel: Path,
    nonce: str, final_layer: bool,
) -> str:
    index = int(manifest.stem.removeprefix("layer-"))
    name = f"model-layer-{uuid.uuid4().hex}"
    print(f"\nBuilding layer {index:02d} from {manifest}", flush=True)
    print(manifest.read_text(encoding="utf-8"), end="", flush=True)
    command(
        "docker", "create", "--name", name, "--interactive", "--network", "none",
        "--mount", mount(source, "/layer-builder/source", readonly=not args.cleanup),
        "--mount", mount(manifest, "/layer-builder/manifest", readonly=True),
        "--mount", mount(script, "/layer-builder/worker.py", readonly=True),
        "--mount", mount(sentinel, "/layer-builder/host-check", readonly=True),
        current_image,
    )
    command("docker", "start", name)
    command(
        "docker", "exec", name, "python", "-u", "/layer-builder/worker.py",
        "worker", "--destination", destination, "--host-check", nonce,
        "--cleanup", str(args.cleanup).lower(),
    )
    command("docker", "stop", "--time", "1", name)
    report_disk_space(
        "Disk capacity after moving or copying layer files, before commit:", source, workspace,
    )
    commit_args = ["docker", "commit", "--no-pause"]
    if final_layer:
        cmd = json.dumps([
            "sh", "-c", 'echo "Model image ready." && ls -la -- "$1"',
            "model-list", destination,
        ])
        commit_args += ["--change", f"CMD {cmd}"]
    output = command(*commit_args, name, capture=True)
    lines = output.splitlines()
    if not lines or not re.fullmatch(r"sha256:[0-9a-f]{64}", lines[-1]):
        raise ValueError("Docker commit did not return an image ID")
    current_image = lines[-1]
    report_disk_space("Disk capacity after commit, before removing the container:", source, workspace)
    command("docker", "rm", name)
    if args.cleanup:
        manifest.unlink()
    return current_image


def report_disk_space(purpose: str, source: Path, workspace: Path) -> None:
    command(
        "bash", "-e", "-c",
        'source "$1"; report_disk_space "$2" "$3" "$4"',
        "report-disk-space",
        str(Path(__file__).resolve().with_name("container-common.sh")),
        purpose, str(source), str(workspace),
    )


def report_build_usage(model_dir: Path, workspace_dir: Path) -> None:
    command(
        "bash", "-e", "-c",
        'source "$1"; report_build_usage "$2" "$3"',
        "report-build-usage",
        str(Path(__file__).resolve().with_name("container-common.sh")),
        str(model_dir), str(workspace_dir),
    )


def main() -> None:
    parser = argparse.ArgumentParser(description="Build file layers with host mounts and Docker commits.")
    subparsers = parser.add_subparsers(dest="operation")
    worker = subparsers.add_parser("worker")
    worker.add_argument("--destination", type=Path, required=True)
    worker.add_argument("--host-check", required=True)
    worker.add_argument("--cleanup", choices=("true", "false"), required=True)
    parser.add_argument("--source-dir", type=Path)
    parser.add_argument("--workspace-dir", type=Path)
    parser.add_argument("--destination")
    parser.add_argument("--image")
    parser.add_argument("--push", choices=("true", "false"))
    parser.add_argument("--cleanup", action="store_true")
    parser.add_argument("--partition", action="store_true")
    parser.add_argument("--layers-per-image", type=int, default=3)
    args = parser.parse_args()
    if args.operation == "worker":
        if Path("/layer-builder/host-check").read_text(encoding="utf-8") != args.host_check:
            raise ValueError("Docker daemon does not see this build's host files")
        move_layer(
            Path("/layer-builder/manifest"),
            Path("/layer-builder/source"),
            args.destination, args.cleanup == "true",
        )
    else:
        if any(value is None for value in (
            args.source_dir, args.workspace_dir, args.destination, args.image, args.push,
        )):
            parser.error("build requires --source-dir, --workspace-dir, --destination, --image and --push")
        if args.layers_per_image <= 0:
            parser.error("--layers-per-image must be positive")
        build(args)


if __name__ == "__main__":
    main()
