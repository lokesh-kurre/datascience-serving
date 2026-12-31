import json
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest


REPOSITORY = Path(__file__).resolve().parents[1]
SERVICES = (
    "copy-external-image",
    "copy-gdrive-files",
    "copy-hf-model",
    "build-slim-tritonserver",
    "copy-local-files",
)

TOOL_STUB = """#!/usr/bin/env python3
import json
import os
from pathlib import Path
import re
import sys

tool = Path(sys.argv[0]).name
args = sys.argv[1:]
entry = {"tool": tool, "args": args, "tmpdir": os.environ["TMPDIR"]}
if tool == "docker" and args[0] == "login":
    entry["token"] = sys.stdin.read()
if tool == "docker" and args[:2] == ["buildx", "build"]:
    context = Path(args[-1])
    entry["dockerfile"] = Path(args[args.index("--file") + 1]).read_text()
    entry["dockerignore"] = (context / ".dockerignore").read_text()
    manifests = [
        context / name
        for name in re.findall(r"source=(layer-[0-9]+\\.txt),target=/layer.txt", entry["dockerfile"])
    ]
    entry["manifest_paths"] = [str(path) for path in manifests]
    entry["paths"] = [
        json.loads(line)
        for manifest in manifests
        for line in manifest.read_text().splitlines()
    ]
    names = re.findall(r"from=(layer_[0-9]+),source=\\.,target=/layer", entry["dockerfile"])
    contexts = dict(
        args[index + 1].split("=", 1)
        for index, value in enumerate(args) if value == "--build-context"
    )
    entry["named_contexts"] = contexts
    if set(names) != set(contexts):
        raise ValueError("Build contexts must match the selected Dockerfile layers")
    for name, manifest in zip(names, manifests, strict=True):
        for line in manifest.read_text().splitlines():
            if not (Path(contexts[name]) / json.loads(line)).exists():
                raise ValueError("A selected layer file is missing from its named context")
if tool == "gdown":
    output = Path(args[args.index("--output") + 1])
    if "--folder" in args:
        (output / "nested").mkdir(parents=True, exist_ok=True)
        (output / ".cache").mkdir()
        (output / "weights.bin").write_bytes(b"weights")
        (output / "nested/config.json").write_text("{}")
        (output / ".cache/payload").write_text("data")
    else:
        output.write_bytes(b"weights")
if tool == "hf":
    output = Path(args[args.index("--local-dir") + 1])
    (output / ".cache/huggingface").mkdir(parents=True, exist_ok=True)
    (output / ".cache/huggingface/metadata").write_text("metadata")
    (output / ".cache/payload").write_text("data")
    (output / "weights.bin").write_bytes(b"weights")
if tool == "git" and args[0] == "config":
    print("submodule.extern/tritonserver.path container-services/build-slim-tritonserver/extern/tritonserver")
with Path(os.environ["TEST_LOG"]).open("a") as stream:
    stream.write(json.dumps(entry) + "\\n")
if tool == "custom-python":
    os.execv(sys.executable, [sys.executable, *args])
if tool == "docker" and (args[:2] == ["buildx", "build"] or args[0] == "build") and os.environ.get("TEST_DOCKER_FAIL"):
    sys.exit(7)
if tool == "docker" and args[:2] == ["buildx", "build"] and os.environ.get("TEST_FAIL_TAG_SUFFIX"):
    tag = args[args.index("--tag") + 1]
    if tag.endswith(os.environ["TEST_FAIL_TAG_SUFFIX"]):
        sys.exit(7)
"""

COMPOSE_STUB = """import json
import os
from pathlib import Path
import sys

args = sys.argv[1:]
output = Path(args[args.index("--work-dir") + 1])
output.mkdir(parents=True, exist_ok=True)
(output / "Dockerfile.compose").write_text("FROM scratch\\n")
with Path(os.environ["TEST_LOG"]).open("a") as stream:
    stream.write(json.dumps({"tool": "compose", "args": args, "tmpdir": os.environ["TMPDIR"]}) + "\\n")
"""


class ContainerServiceTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.root = Path(self.temporary.name)
        for service in SERVICES:
            destination = self.root / "container-services" / service
            destination.mkdir(parents=True)
            for name in ("Makefile", "scripts"):
                source = REPOSITORY / "container-services" / service / name
                if source.is_dir():
                    shutil.copytree(source, destination / name)
                else:
                    shutil.copy2(source, destination / name)
        wrapper = Path("container-services/build-slim-tritonserver/Dockerfile")
        shutil.copy2(REPOSITORY / wrapper, self.root / wrapper)
        shutil.copytree(REPOSITORY / "scripts", self.root / "scripts", ignore=shutil.ignore_patterns("__pycache__"))
        self.log = self.root / "commands.jsonl"
        bin_dir = self.root / "bin"
        bin_dir.mkdir()
        for tool in ("docker", "skopeo", "gdown", "hf", "git", "custom-python"):
            script = bin_dir / tool
            script.write_text(TOOL_STUB)
            script.chmod(0o755)
        source = self.root / "container-services/build-slim-tritonserver/extern/tritonserver"
        source.mkdir(parents=True)
        (source / "compose.py").write_text(COMPOSE_STUB)
        (self.root / ".gitmodules").write_text("[submodule \"extern/tritonserver\"]\n")
        (self.root / ".env").write_text(
            "DOCKERHUB_USERNAME=envuser\n"
            "DOCKERHUB_TOKEN=test-hub-token\n"
            "EXTERNAL_SOURCE_IMAGE=ghcr.io/owner/path/image:latest\n"
            "EXTERNAL_SOURCE_USERNAME=envuser\n"
            "SOURCE_ACCESS_TOKEN=test-source-token\n"
            "GDRIVE_FILE_ID=unrelated-drive-config\n"
        )
        self.environment = dict(
            os.environ,
            PATH=str(bin_dir) + os.pathsep + os.environ["PATH"],
            TEST_LOG=str(self.log),
            DOCKER_CONFIG=str(self.root / "docker-config"),
        )
        for name in (
            "ROOT_DIR", "BUILD_DIR", "TMPDIR", "PYTHONPYCACHEPREFIX", "HF_REPO", "HF_TOKEN", "HF_LOCAL_DIR",
            "HF_WORK_DIR", "GDRIVE_WORK_DIR", "LOCAL_WORK_DIR",
            "LOCAL_OUTPUT_IMAGE", "TRITON_OUTPUT_IMAGE", "TRITON_WRAPPER_IMAGE",
            "TRITON_TAG", "TRITON_BACKENDS", "TRITON_REPOAGENTS",
            "TRITON_ENABLE_GPU", "TRITON_SKIP_PULL", "TRITON_VERBOSE", "TRITON_RUNNER", "PUSH",
            "EXTERNAL_SOURCE_IMAGE", "EXTERNAL_SOURCE_USERNAME", "SOURCE_ACCESS_TOKEN",
            "DOCKERHUB_USERNAME", "DOCKERHUB_TOKEN", "EXTERNAL_OUTPUT_IMAGE",
            "GDRIVE_FILE_ID", "GDRIVE_FILE_NAME", "GDRIVE_IS_FOLDER", "GDRIVE_OUTPUT_IMAGE",
            "GDRIVE_LOCAL_DIR",
            "HF_OUTPUT_IMAGE", "TRITON_SRC", "TRITON_FULL_IMAGE", "TRITON_MIN_IMAGE",
            "TRITON_DOCKERFILE_DIR",
            "CLEANUP_LOCAL_FILES", "TEST_DOCKER_FAIL",
            "LOCAL_SOURCE_DIR", "LOCAL_DESTINATION_DIR", "PARTITION_IMAGES", "LAYERS_PER_IMAGE",
            "LAYER_BYTES", "TEST_FAIL_TAG_SUFFIX",
        ):
            self.environment.pop(name, None)

    def run_make(self, target: str, *variables: str, success: bool = True) -> list[dict]:
        self.log.write_text("")
        result = subprocess.run(
            [
                "make", "--no-print-directory", "-f", str(REPOSITORY / "Makefile"),
                f"ROOT_DIR={self.root}", target, *variables,
            ],
            cwd=self.root,
            env=self.environment,
            capture_output=True,
            text=True,
        )
        self.assertEqual(result.returncode == 0, success, result.stdout + result.stderr)
        self.last_output = result.stdout + result.stderr
        self.assertNotIn("test-source-token", result.stdout + result.stderr)
        self.assertNotIn("test-hub-token", result.stdout + result.stderr)
        entries = [json.loads(line) for line in self.log.read_text().splitlines()]
        for entry in entries:
            self.assertEqual(entry["tmpdir"], str(self.root / "build/tmp"))
            for manifest in entry.get("manifest_paths", []):
                self.assertTrue(Path(manifest).is_relative_to(self.root / "build"))
        return entries

    def test_external_alias_loads_env_and_honors_command_line_overrides(self) -> None:
        entries = self.run_make("push-external2hub")
        copy = next(item for item in entries if item["tool"] == "skopeo")
        self.assertIn("--all", copy["args"])
        self.assertEqual(copy["args"][-1], "docker://envuser/external:image-latest")
        entries = self.run_make(
            "push-external2hub", "EXTERNAL_SOURCE_IMAGE=nvcr.io/nvidia/tritonserver:24.05-py3",
            "EXTERNAL_SOURCE_USERNAME=", "DOCKERHUB_USERNAME=cliuser",
        )
        copy = next(item for item in entries if item["tool"] == "skopeo")
        self.assertEqual(copy["args"][-1], "docker://cliuser/external:tritonserver-24.05-py3")
        login = next(
            item for item in entries
            if item["tool"] == "docker" and item["args"][:2] == ["login", "nvcr.io"]
        )
        self.assertIn("$oauthtoken", login["args"])

    def test_partial_source_credentials_fail_without_copying(self) -> None:
        entries = self.run_make("push-external2hub", "SOURCE_ACCESS_TOKEN=", success=False)
        self.assertFalse(any(item["tool"] == "skopeo" for item in entries))

    def test_gdrive_alias_packages_files_and_folders_under_data(self) -> None:
        for folder in ("false", "true"):
            with self.subTest(folder=folder):
                downloads = self.run_make(
                    "pull-gdrive2local", "GDRIVE_FILE_ID=drive-id",
                    f"GDRIVE_IS_FOLDER={folder}", "GDRIVE_FILE_NAME=my $$file.bin",
                )
                entries = self.run_make(
                    "push-gdrive2hub", "GDRIVE_FILE_ID=drive-id",
                    f"GDRIVE_IS_FOLDER={folder}", "GDRIVE_FILE_NAME=my $$file.bin",
                    "PUSH=false", "CLEANUP_LOCAL_FILES=true",
                )
                build = next(
                    item for item in entries
                    if item["tool"] == "docker" and item["args"][:2] == ["buildx", "build"]
                )
                self.assertIn("--load", build["args"])
                self.assertIn('ENV MODEL_DIR="/data"', build["dockerfile"])
                self.assertIn('ENV FILE_ID="drive-id"', build["dockerfile"])
                self.assertNotIn(".tar", build["dockerfile"])
                if folder == "true":
                    self.assertIn("nested/config.json", build["paths"])
                    self.assertIn(".cache/payload", build["paths"])
                else:
                    self.assertEqual(build["paths"], ["my $file.bin"])
                self.assertFalse(any(item["tool"] == "gdown" for item in entries))
                download = next(item for item in downloads if item["tool"] == "gdown")
                self.assertIn(str(self.root / "build/gdrive"), " ".join(download["args"]))
                self.assertEqual(list((self.root / "build/gdrive").glob("run.*")), [])

    def test_gdrive_default_filename_with_workflow_cleanup_enabled(self) -> None:
        self.environment["CLEANUP_LOCAL_FILES"] = "true"
        self.environment["PARTITION_IMAGES"] = "false"
        self.run_make("pull-gdrive2local", "GDRIVE_FILE_ID=drive-id")
        entries = self.run_make("push-gdrive2hub", "GDRIVE_FILE_ID=drive-id", "PUSH=false")
        build = next(
            item for item in entries
            if item["tool"] == "docker" and item["args"][:2] == ["buildx", "build"]
        )
        self.assertEqual(build["paths"], ["drive-id"])
        self.assertIn('ENV FILE_NAME="drive-id"', build["dockerfile"])
        self.assertEqual(list((self.root / "build/gdrive").glob("run.*")), [])

    def test_hf_packaging_and_download_only_alias(self) -> None:
        self.run_make("pull-hf2local", "HF_REPO=owner/model")
        entries = self.run_make(
            "push-hf2hub", "HF_REPO=owner/model", "PUSH=false", "CLEANUP_LOCAL_FILES=true"
        )
        build = next(
            item for item in entries
            if item["tool"] == "docker" and item["args"][:2] == ["buildx", "build"]
        )
        self.assertIn('ENV HF_MODEL="model"', build["dockerfile"])
        self.assertIn('ENV MODEL_DIR="/hf_hub/model"', build["dockerfile"])
        self.assertNotIn("ENV FILE_ID", build["dockerfile"])
        self.assertIn(".cache/payload", build["paths"])
        self.assertNotIn(".cache/huggingface/metadata", build["paths"])
        self.assertEqual(list((self.root / "build/hf").glob("run.*")), [])
        entries = self.run_make("pull-hf2local", "HF_REPO=owner/model")
        self.assertEqual([item["tool"] for item in entries], ["hf"])
        self.assertTrue((self.root / "build/hf/model/weights.bin").is_file())

    def test_hf_build_reuses_download_without_downloader(self) -> None:
        self.run_make("pull-hf2local", "HF_REPO=owner/model")
        (self.root / "bin/hf").unlink()
        entries = self.run_make("build-hf-image", "HF_REPO=owner/model")
        self.assertFalse(any(item["tool"] == "hf" for item in entries))
        build = next(
            item for item in entries
            if item["tool"] == "docker" and item["args"][:2] == ["buildx", "build"]
        )
        self.assertIn("weights.bin", build["paths"])
        self.assertIn(".cache/payload", build["paths"])
        self.assertNotIn(".cache/huggingface/metadata", build["paths"])
        self.assertTrue((self.root / "build/hf/model/.cache/huggingface/metadata").is_file())
        self.assertTrue((self.root / "build/hf/model/weights.bin").is_file())

    def test_local_defaults_retain_downloads_and_manifests(self) -> None:
        self.run_make("pull-hf2local", "HF_REPO=owner/model")
        self.run_make("push-hf2hub", "HF_REPO=owner/model", "PUSH=false")
        run = self.root / "build/hf/.images/model"
        self.assertTrue((run / "source/weights.bin").exists())
        self.assertTrue((self.root / "build/hf/model/weights.bin").exists())
        self.assertTrue((run / "context/layer-00.txt").exists())

    def test_hf_repository_from_env_and_explicit_override(self) -> None:
        with (self.root / ".env").open("a") as stream:
            stream.write("HF_REPO=owner/env-model\n")
        entries = self.run_make("pull-hf2local")
        self.assertEqual(entries[0]["args"][:2], ["download", "owner/env-model"])
        self.assertTrue((self.root / "build/hf/env-model/weights.bin").is_file())
        entries = self.run_make("push-hf2hub", "PUSH=false")
        build = next(
            item for item in entries
            if item["tool"] == "docker" and item["args"][:2] == ["buildx", "build"]
        )
        self.assertIn('ENV HF_MODEL="env-model"', build["dockerfile"])
        self.assertIn('ENV MODEL_DIR="/hf_hub/env-model"', build["dockerfile"])
        entries = self.run_make("pull-hf2local", "HF_REPO=other/explicit-model")
        self.assertEqual(entries[0]["args"][:2], ["download", "other/explicit-model"])
        self.assertTrue((self.root / "build/hf/explicit-model/weights.bin").is_file())
        entries = self.run_make("pull-hf2local", "HF_LOCAL_DIR=build/custom-hf")
        self.assertEqual(
            entries[0]["args"][entries[0]["args"].index("--local-dir") + 1],
            str(self.root / "build/custom-hf"),
        )
        self.assertTrue((self.root / "build/custom-hf/weights.bin").is_file())
        entries = self.run_make("pull-hf2local", "HF_LOCAL_DIR=")
        self.assertEqual(
            entries[0]["args"][entries[0]["args"].index("--local-dir") + 1],
            str(self.root / "build/hf/env-model"),
        )

    def test_failed_build_retains_files_even_when_cleanup_enabled(self) -> None:
        self.run_make("pull-hf2local", "HF_REPO=owner/model")
        self.environment["TEST_DOCKER_FAIL"] = "1"
        self.run_make(
            "push-hf2hub", "HF_REPO=owner/model", "PUSH=false",
            "CLEANUP_LOCAL_FILES=true", success=False,
        )
        run = self.root / "build/hf/.images/model"
        self.assertTrue((run / "source/weights.bin").exists())
        self.assertTrue((self.root / "build/hf/model/weights.bin").exists())
        self.assertTrue((run / "context/layer-00.txt").exists())

    def test_service_specific_image_settings_are_independent(self) -> None:
        with (self.root / ".env").open("a") as stream:
            stream.write(
                "LOCAL_OUTPUT_IMAGE=envuser/offline:weights\n"
                "TRITON_OUTPUT_IMAGE=envuser/triton:custom\n"
            )
        source = self.root / "offline"
        source.mkdir()
        (source / "weights.bin").write_bytes(b"weights")
        entries = self.run_make(
            "push-local2hub", f"LOCAL_SOURCE_DIR={source}", "PUSH=false",
        )
        build = next(
            item for item in entries
            if item["tool"] == "docker" and item["args"][:2] == ["buildx", "build"]
        )
        self.assertIn("envuser/offline:weights", build["args"])
        self.assertNotIn("envuser/triton:custom", build["args"])
        entries = self.run_make("push-triton2hub", "TRITON_BACKENDS=python")
        build = next(
            item for item in entries
            if item["tool"] == "docker" and item["args"][0] == "build"
        )
        self.assertIn("envuser/triton:custom", build["args"])
        self.assertNotIn("envuser/offline:weights", build["args"])
        compose = next(item for item in entries if item["tool"] == "compose")
        self.assertEqual(compose["args"].count("--backend"), 1)
        self.assertEqual(compose["args"][compose["args"].index("--backend") + 1], "python")

    def test_triton_alias_uses_moved_source_and_shared_build_directory(self) -> None:
        entries = self.run_make("push-triton2hub", "TRITON_TAG=24.05", "TRITON_ENABLE_GPU=OFF")
        compose = next(item for item in entries if item["tool"] == "compose")
        gpu_index = compose["args"].index("--enable-gpu")
        self.assertEqual(compose["args"][gpu_index + 1], "false")
        self.assertIn(str(self.root / "build/docker"), compose["args"])
        pushes = [
            item["args"][-1] for item in entries
            if item["tool"] == "docker" and item["args"][0] == "push"
        ]
        self.assertEqual(
            pushes,
            ["envuser/tritonserver:24.05-py3-slim", "envuser/tritonserver:24.05-py3-slim-fastapi"],
        )
        update = next(
            item for item in entries
            if item["tool"] == "git" and "submodule" in item["args"]
        )
        self.assertEqual(update["args"][-1], "container-services/build-slim-tritonserver/extern/tritonserver")

    def test_model_build_targets_load_locally_even_when_push_requested(self) -> None:
        source = self.root / "offline"
        source.mkdir()
        (source / "weights.bin").write_bytes(b"weights")
        for target, variables in (
            ("build-hf-image", ["HF_REPO=owner/model"]),
            ("build-gdrive-image", ["GDRIVE_FILE_ID=drive-id"]),
            ("build-local-image", [
                f"LOCAL_SOURCE_DIR={source}", "LOCAL_OUTPUT_IMAGE=envuser/offline:model",
            ]),
        ):
            with self.subTest(target=target):
                if target == "build-hf-image":
                    self.run_make("pull-hf2local", *variables)
                elif target == "build-gdrive-image":
                    self.run_make("pull-gdrive2local", *variables)
                entries = self.run_make(target, *variables, "PUSH=true")
                build = next(
                    item for item in entries
                    if item["tool"] == "docker" and item["args"][:2] == ["buildx", "build"]
                )
                self.assertIn("--load", build["args"])
                self.assertNotIn("--push", build["args"])
                self.assertFalse(any(item["tool"] in ("hf", "gdown") for item in entries))
                self.assertFalse(any(
                    item["tool"] == "docker" and item["args"][0] in ("login", "push")
                    for item in entries
                ))
        self.assertTrue((source / "weights.bin").exists())

    def test_gdrive_build_reuses_file_and_folder_without_downloader(self) -> None:
        for folder in ("false", "true"):
            downloads = self.run_make(
                "pull-gdrive2local", f"GDRIVE_FILE_ID=drive-{folder}",
                f"GDRIVE_IS_FOLDER={folder}",
            )
            self.assertEqual([item["tool"] for item in downloads], ["gdown"])
        (self.root / "bin/gdown").unlink()
        for folder in ("false", "true"):
            with self.subTest(folder=folder):
                entries = self.run_make(
                    "build-gdrive-image", f"GDRIVE_FILE_ID=drive-{folder}",
                    f"GDRIVE_IS_FOLDER={folder}",
                )
                self.assertFalse(any(item["tool"] == "gdown" for item in entries))
                build = next(
                    item for item in entries
                    if item["tool"] == "docker" and item["args"][:2] == ["buildx", "build"]
                )
                self.assertIn(
                    "nested/config.json" if folder == "true" else "drive-false",
                    build["paths"],
                )

    def test_missing_downloads_fail_without_starting_a_downloader(self) -> None:
        for target, variables in (
            ("build-hf-image", ["HF_REPO=owner/model"]),
            ("push-hf2hub", ["HF_REPO=owner/model"]),
            ("build-gdrive-image", ["GDRIVE_FILE_ID=drive-id"]),
            ("push-gdrive2hub", ["GDRIVE_FILE_ID=drive-id"]),
        ):
            with self.subTest(target=target):
                entries = self.run_make(target, *variables, success=False)
                self.assertEqual(entries, [])

    def test_hf_partition_cleanup_removes_source_and_filtered_hard_links(self) -> None:
        source = self.root / "build/hf/model"
        (source / ".cache/huggingface").mkdir(parents=True)
        (source / ".cache/huggingface/metadata").write_text("retain")
        for index in range(8):
            (source / f"shard-{index}.bin").write_bytes(b"x" * 6)
        self.environment["TEST_FAIL_TAG_SUFFIX"] = ".01"
        self.run_make(
            "build-hf-image", "HF_REPO=owner/model",
            "PARTITION_IMAGES=true", "LAYERS_PER_IMAGE=3",
            "LAYER_BYTES=10", "CLEANUP_LOCAL_FILES=true", success=False,
        )
        run = self.root / "build/hf/.images/model"
        remaining = [f"shard-{index}.bin" for index in range(3, 8)]
        self.assertEqual(sorted(p.name for p in source.glob("*.bin")), remaining)
        self.assertEqual(sorted(p.name for p in (run / "source").glob("*.bin")), remaining)
        self.assertTrue((source / ".cache/huggingface/metadata").is_file())

    def test_triton_build_target_builds_both_images_without_publishing(self) -> None:
        for variables in ([], ["SOURCE_ACCESS_TOKEN="]):
            with self.subTest(variables=variables):
                entries = self.run_make(
                    "build-triton-image", "TRITON_ACTION=build-and-push", *variables,
                )
                builds = [
                    item for item in entries
                    if item["tool"] == "docker" and item["args"][0] == "build"
                ]
                self.assertEqual(len(builds), 2)
                base = builds[0]["args"][builds[0]["args"].index("-t") + 1]
                self.assertIn(f"BASE_IMAGE={base}", builds[1]["args"])
                self.assertFalse(any(
                    item["tool"] == "docker" and item["args"][0] == "push"
                    for item in entries
                ))
                logins = [
                    item for item in entries
                    if item["tool"] == "docker" and item["args"][0] == "login"
                ]
                self.assertEqual(
                    [item["args"][1] for item in logins], ["nvcr.io"] if not variables else [],
                )

    def test_triton_build_failure_stops_before_wrapper(self) -> None:
        self.environment["TEST_DOCKER_FAIL"] = "1"
        entries = self.run_make("build-triton-image", success=False)
        builds = [
            item for item in entries if item["tool"] == "docker" and item["args"][0] == "build"
        ]
        self.assertEqual(len(builds), 1)
        self.assertFalse(any(
            item["tool"] == "docker" and item["args"][0] == "push" for item in entries
        ))

    def test_triton_compose_honors_shared_python_override(self) -> None:
        entries = self.run_make("push-triton2hub", "TRITON_ACTION=compose", "PYTHON=custom-python")
        self.assertEqual([item["tool"] for item in entries], ["custom-python", "compose"])
        self.run_make(
            "push-triton2hub", "TRITON_ACTION=compose", "PYTHON=missing-triton-python",
            success=False,
        )
        self.run_make("push-triton2hub", "TRITON_ACTION=--help", success=False)
        self.run_make("push-triton2hub", "TRITON_ACTION=", success=False)

    def test_removed_root_targets_are_not_accessible(self) -> None:
        for target in (
            "hf2hub", "gdrive2hub", "local2hub", "external2hub", "triton2hub",
            "copy-external-image", "copy-gdrive-files", "copy-hf-model",
            "build-slim-tritonserver", "info", "build", "compose",
            "push-minimal", "build-fastapi-wrapper", "push-fastapi-wrapper",
        ):
            with self.subTest(target=target):
                result = subprocess.run(
                    [
                        "make", "--no-print-directory", "--dry-run",
                        "-f", str(REPOSITORY / "Makefile"),
                        f"ROOT_DIR={self.root}", target,
                    ],
                    cwd=self.root,
                    env=self.environment,
                    capture_output=True,
                    text=True,
                )
                self.assertNotEqual(result.returncode, 0)
                self.assertIn("No rule to make target", result.stderr)

    def test_150_gb_offline_source_partitions_into_three_pushed_images(self) -> None:
        source = self.root / "offline"
        source.mkdir()
        for index in range(8):
            with (source / f"shard-{index}.bin").open("wb") as stream:
                stream.truncate(20_000_000_000 if index < 7 else 10_000_000_000)
        entries = self.run_make(
            "push-local2hub", f"LOCAL_SOURCE_DIR={source}", "LOCAL_OUTPUT_IMAGE=envuser/test:model-A",
            "PARTITION_IMAGES=true", "LAYERS_PER_IMAGE=3",
        )
        builds = [
            item for item in entries
            if item["tool"] == "docker" and item["args"][:2] == ["buildx", "build"]
        ]
        self.assertEqual(
            [item["args"][item["args"].index("--tag") + 1] for item in builds],
            [f"envuser/test:model-A.{part:02d}" for part in range(3)],
        )
        self.assertEqual([len(item["paths"]) for item in builds], [3, 3, 2])
        self.assertEqual(
            [sorted(item["named_contexts"]) for item in builds],
            [
                ["layer_00", "layer_01", "layer_02"],
                ["layer_03", "layer_04", "layer_05"],
                ["layer_06", "layer_07"],
            ],
        )
        self.assertTrue(all("!layers/" not in item["dockerignore"] for item in builds))
        workspace = self.root / "build/local"
        for part, build in enumerate(builds):
            dockerfile = workspace / f"Dockerfile.{part:02d}"
            self.assertEqual(build["args"][build["args"].index("--file") + 1], str(dockerfile))
            self.assertEqual(dockerfile.read_text(), build["dockerfile"])
        self.assertEqual(
            sorted(name for item in builds for name in item["paths"]),
            [f"shard-{index}.bin" for index in range(8)],
        )
        self.assertTrue(all("--push" in item["args"] for item in builds))
        self.assertNotIn("!layer-00.txt", builds[1]["dockerignore"])
        self.assertTrue((source / "shard-0.bin").exists())
        self.assertFalse(any(item["tool"] in ("gdown", "hf") for item in entries))

    def test_offline_default_is_one_image_without_source_deletion(self) -> None:
        source = self.root / "offline"
        source.mkdir()
        (source / "weights.bin").write_bytes(b"weights")
        entries = self.run_make(
            "push-local2hub", "LOCAL_SOURCE_DIR=offline", "LOCAL_OUTPUT_IMAGE=envuser/test:model-A",
            "PUSH=false",
        )
        builds = [
            item for item in entries
            if item["tool"] == "docker" and item["args"][:2] == ["buildx", "build"]
        ]
        self.assertEqual(len(builds), 1)
        self.assertIn("envuser/test:model-A", builds[0]["args"])
        self.assertIn("--load", builds[0]["args"])
        self.assertEqual(sorted(builds[0]["named_contexts"]), ["layer_00"])
        self.assertNotIn("!layers/", builds[0]["dockerignore"])
        self.assertTrue((source / "weights.bin").exists())

    def test_model_builds_reuse_workspaces_and_keep_verbose_dockerfiles(self) -> None:
        self.run_make("pull-hf2local", "HF_REPO=owner/model")
        self.run_make("pull-gdrive2local", "GDRIVE_FILE_ID=drive-id")
        source = self.root / "offline"
        source.mkdir()
        (source / "weights.bin").write_bytes(b"weights")
        for target, variables, workspace in (
            ("build-hf-image", ["HF_REPO=owner/model"], "build/hf/.images/model"),
            ("build-gdrive-image", ["GDRIVE_FILE_ID=drive-id"], "build/gdrive/.images/drive-id"),
            ("build-local-image", [
                f"LOCAL_SOURCE_DIR={source}", "LOCAL_OUTPUT_IMAGE=envuser/test:model",
            ], "build/local"),
        ):
            with self.subTest(target=target):
                builds = []
                for _ in range(2):
                    entries = self.run_make(target, *variables)
                    builds.append(next(
                        item for item in entries
                        if item["tool"] == "docker" and item["args"][:2] == ["buildx", "build"]
                    ))
                expected = self.root / workspace / "Dockerfile"
                self.assertEqual(
                    [item["args"][item["args"].index("--file") + 1] for item in builds],
                    [str(expected), str(expected)],
                )
                self.assertEqual(expected.read_text(), builds[-1]["dockerfile"])
                self.assertIn(f"Dockerfile: {expected}", self.last_output)
                self.assertIn(expected.read_text(), self.last_output)
                self.assertIn("Layer manifest:", self.last_output)
                disk_purpose = self.last_output.index(
                    "Checking free disk space before grouping model files"
                )
                disk_command = self.last_output.index("Command: df -h", disk_purpose)
                disk_table = self.last_output.index("Filesystem", disk_command)
                grouping = self.last_output.index(
                    "Preparing size-limited model layers and file manifests", disk_table
                )
                self.assertLess(disk_purpose, disk_command)
                self.assertLess(disk_command, disk_table)
                self.assertLess(disk_table, grouping)
                self.assertIn("Building model image", self.last_output)
                self.assertIn("Command: docker buildx build", self.last_output)
                self.assertTrue(all("--progress=plain" not in item["args"] for item in builds))
                self.assertEqual(builds[0]["named_contexts"], builds[1]["named_contexts"])
        self.assertTrue((source / "weights.bin").is_file())

    def test_workflows_check_disk_capacity_before_each_make_command(self) -> None:
        workflows = REPOSITORY / ".github/workflows"
        for workflow in workflows.glob("*.yml"):
            lines = workflow.read_text().splitlines()
            for index, line in enumerate(lines):
                if "make " not in line:
                    continue
                with self.subTest(workflow=workflow.name, line=index + 1):
                    self.assertGreater(index, 0)
                    self.assertIn("df -h", lines[index - 1])

    def test_workspace_refresh_preserves_sources_and_rejects_unowned_paths(self) -> None:
        source = self.root / "offline"
        source.mkdir()
        (source / "weights.bin").write_bytes(b"weights")
        variables = [f"LOCAL_SOURCE_DIR={source}", "LOCAL_OUTPUT_IMAGE=envuser/test:model"]
        for workspace in (source, source / "nested"):
            with self.subTest(workspace=workspace):
                entries = self.run_make(
                    "build-local-image", *variables, f"LOCAL_WORK_DIR={workspace}",
                    success=False,
                )
                self.assertEqual(entries, [])
                self.assertIn("separate from the original source", self.last_output)
        workspace = self.root / "build/local"
        (workspace / "context").mkdir(parents=True)
        sentinel = workspace / "context/user-data"
        sentinel.write_text("retain")
        self.run_make("build-local-image", *variables, success=False)
        self.assertIn("unowned build files", self.last_output)
        self.assertEqual(sentinel.read_text(), "retain")
        self.assertEqual((source / "weights.bin").read_bytes(), b"weights")

    def test_workspace_lock_rejects_concurrent_build_without_refreshing(self) -> None:
        import fcntl

        source = self.root / "offline"
        source.mkdir()
        (source / "weights.bin").write_bytes(b"weights")
        workspace = self.root / "build/local"
        workspace.mkdir(parents=True)
        descriptor = os.open(workspace, os.O_RDONLY)
        try:
            fcntl.flock(descriptor, fcntl.LOCK_EX)
            entries = self.run_make(
                "build-local-image", f"LOCAL_SOURCE_DIR={source}",
                "LOCAL_OUTPUT_IMAGE=envuser/test:model", success=False,
            )
            self.assertEqual(entries, [])
            self.assertIn("workspace is already in use", self.last_output)
            self.assertFalse((workspace / ".layered-image-workspace").exists())
        finally:
            os.close(descriptor)
        self.assertTrue((source / "weights.bin").is_file())

    def test_workspace_refresh_rejects_symlinked_generated_directories(self) -> None:
        source = self.root / "offline"
        source.mkdir()
        (source / "weights.bin").write_bytes(b"weights")
        variables = [f"LOCAL_SOURCE_DIR={source}", "LOCAL_OUTPUT_IMAGE=envuser/test:model"]
        self.run_make("build-local-image", *variables)
        context = self.root / "build/local/context"
        shutil.rmtree(context)
        context.symlink_to(source, target_is_directory=True)
        self.run_make("build-local-image", *variables, success=False)
        self.assertIn("Unsafe generated workspace path", self.last_output)
        self.assertTrue(context.is_symlink())
        self.assertEqual((source / "weights.bin").read_bytes(), b"weights")

    def test_partition_failure_deletes_only_completed_image_sources(self) -> None:
        source = self.root / "offline"
        source.mkdir()
        for index in range(8):
            (source / f"shard-{index}.bin").write_bytes(b"x" * 6)
        self.environment["TEST_FAIL_TAG_SUFFIX"] = ".01"
        self.run_make(
            "push-local2hub", f"LOCAL_SOURCE_DIR={source}", "LOCAL_OUTPUT_IMAGE=envuser/test:model-A",
            "PUSH=false", "PARTITION_IMAGES=true", "LAYERS_PER_IMAGE=3",
            "LAYER_BYTES=10", "CLEANUP_LOCAL_FILES=true", success=False,
        )
        self.assertEqual(
            sorted(path.name for path in source.iterdir()),
            [f"shard-{index}.bin" for index in range(3, 8)],
        )
        run = self.root / "build/local"
        self.assertEqual(
            sorted(path.name for path in (run / "context").glob("layer-*.txt")),
            [f"layer-{index:02d}.txt" for index in range(3, 8)],
        )


if __name__ == "__main__":
    unittest.main()
