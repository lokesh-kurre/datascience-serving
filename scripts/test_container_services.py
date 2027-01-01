import json
import os
from pathlib import Path
import re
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
import csv
import json
import os
from pathlib import Path
import sys

tool = Path(sys.argv[0]).name
args = sys.argv[1:]
entry = {"tool": tool, "args": args, "tmpdir": os.environ["TMPDIR"]}
if tool == "docker" and args[0] == "login":
    entry["token"] = sys.stdin.read()
if tool == "docker" and args[0] == "create":
    mounts = {}
    for index, value in enumerate(args):
        if value == "--mount":
            fields = dict(part.split("=", 1) for part in next(csv.reader([args[index + 1]]))
                          if "=" in part)
            mounts[fields["dst"]] = fields["src"]
    entry["mounts"] = mounts
    entry["paths"] = [
        json.loads(line) for line in Path(mounts["/layer-builder/manifest"]).read_text().splitlines()
    ]
if tool == "docker" and args[0] == "exec":
    entries = [json.loads(line) for line in Path(os.environ["TEST_LOG"]).read_text().splitlines()]
    create = next(item for item in reversed(entries)
                  if item["tool"] == "docker" and item["args"][:2] == ["create", "--name"]
                  and item["args"][2] == args[1])
    mounts = create["mounts"]
    root = Path(os.environ["TEST_LOG"]).parent
    sys.path.insert(0, str(root / "scripts"))
    from commit_file_layers import move_layer
    source = Path(mounts["/layer-builder/source"])
    move_layer(Path(mounts["/layer-builder/manifest"]), source, root / "fake-image" / args[1],
               args[args.index("--cleanup") + 1] == "true")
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
if tool == "hf" and "--dry-run" not in args:
    output = Path(args[args.index("--local-dir") + 1])
    (output / ".cache/huggingface").mkdir(parents=True, exist_ok=True)
    (output / ".cache/huggingface/metadata").write_text("metadata")
    (output / ".cache/payload").write_text("data")
    (output / "weights.bin").write_bytes(b"weights")
if tool == "git" and args[0] == "config":
    print("submodule.extern/tritonserver.path container-services/build-slim-tritonserver/extern/tritonserver")
if tool == "stat":
    if args[-1] == os.environ["TEST_ROOT"]:
        print(os.environ["TEST_ROOT_MOUNT"])
    elif args[-1] == os.environ.get("TEST_CONTEXT_PATH"):
        print(os.environ.get("TEST_CONTEXT_MOUNT", os.environ["TEST_SOURCE_MOUNT"]))
    else:
        print(os.environ["TEST_SOURCE_MOUNT"])
with Path(os.environ["TEST_LOG"]).open("a") as stream:
    stream.write(json.dumps(entry) + "\\n")
if tool == "hf" and "--dry-run" in args and os.environ.get("TEST_HF_DRY_RUN_FAIL"):
    sys.exit(7)
if tool == "custom-python":
    os.execv(sys.executable, [sys.executable, *args])
if tool == "docker" and args[0] == "commit" and os.environ.get("TEST_DOCKER_FAIL_COMMIT"):
    sys.exit(7)
if tool == "docker" and args[0] == "commit":
    print("sha256:" + "1" * 64)
if tool == "docker" and args[0] == "start" and os.environ.get("TEST_DOCKER_FAIL"):
    sys.exit(7)
if tool == "docker" and args[0] == "push" and os.environ.get("TEST_FAIL_TAG_SUFFIX"):
    if args[-1].endswith(os.environ["TEST_FAIL_TAG_SUFFIX"]):
        sys.exit(7)
if tool == "docker" and args[0] == "build" and os.environ.get("TEST_DOCKER_FAIL"):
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
            "HF_DRY_RUN",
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
            "CLEANUP_LOCAL_FILES", "TEST_DOCKER_FAIL", "TEST_DOCKER_FAIL_COMMIT", "TEST_HF_DRY_RUN_FAIL",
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

    def test_hf_download_previews_files_before_download(self) -> None:
        source = self.root / "build/hf/model"
        entries = self.run_make("pull-hf2local", "HF_REPO=owner/model")
        downloads = [entry["args"] for entry in entries if entry["tool"] == "hf"]
        self.assertEqual(downloads, [
            ["download", "owner/model", "--local-dir", str(source), "--dry-run"],
            ["download", "owner/model", "--local-dir", str(source)],
        ])
        self.assertTrue((source / "weights.bin").exists())

    def test_hf_download_stops_when_preview_fails(self) -> None:
        self.environment["TEST_HF_DRY_RUN_FAIL"] = "1"
        entries = self.run_make("pull-hf2local", "HF_REPO=owner/model", success=False)
        downloads = [entry["args"] for entry in entries if entry["tool"] == "hf"]
        self.assertEqual(len(downloads), 1)
        self.assertIn("--dry-run", downloads[0])
        self.assertFalse((self.root / "build/hf/model/weights.bin").exists())

    def test_hf_preview_only_does_not_download_or_build(self) -> None:
        source = self.root / "build/hf/model"
        entries = self.run_make("pull-hf2local", "HF_REPO=owner/model", "HF_DRY_RUN=true")
        downloads = [entry["args"] for entry in entries if entry["tool"] == "hf"]
        self.assertEqual(downloads, [
            ["download", "owner/model", "--local-dir", str(source), "--dry-run"],
        ])
        self.assertFalse((source / "weights.bin").exists())
        self.assertFalse(any(entry["tool"] == "docker" for entry in entries))

    def test_hf_download_rejects_invalid_preview_option(self) -> None:
        entries = self.run_make(
            "pull-hf2local", "HF_REPO=owner/model", "HF_DRY_RUN=invalid", success=False,
        )
        self.assertIn("HF_DRY_RUN must be true or false", self.last_output)
        self.assertFalse(any(entry["tool"] == "hf" for entry in entries))

    def test_gdrive_download_disk_checks_deduplicate_mounts(self) -> None:
        for tool in ("stat", "df"):
            script = self.root / "bin" / tool
            script.write_text(TOOL_STUB)
            script.chmod(0o755)
        self.environment["TEST_ROOT"] = str(self.root)
        source = self.root / "build/gdrive/drive-id"
        for distinct in (False, True):
            with self.subTest(distinct=distinct):
                self.environment["TEST_ROOT_MOUNT"] = "/root-mount"
                self.environment["TEST_SOURCE_MOUNT"] = "/source-mount" if distinct else "/root-mount"
                entries = self.run_make("pull-gdrive2local", "GDRIVE_FILE_ID=drive-id")
                checks = [entry["args"] for entry in entries if entry["tool"] == "df"]
                expected = ["-h", str(source)] + ([str(self.root)] if distinct else [])
                self.assertEqual(checks, [expected, expected])

    def test_build_disk_checks_deduplicate_mounts(self) -> None:
        for tool in ("stat", "df", "du"):
            script = self.root / "bin" / tool
            script.write_text(TOOL_STUB)
            script.chmod(0o755)
        self.environment["TEST_ROOT"] = str(self.root)
        source = self.root / "offline"
        source.mkdir()
        (source / "weights.bin").write_bytes(b"weights")
        context = self.root / "build/local"
        self.environment["TEST_CONTEXT_PATH"] = str(context)
        for distinct in (False, True):
            with self.subTest(distinct=distinct):
                self.environment["TEST_SOURCE_MOUNT"] = "/source-mount"
                self.environment["TEST_ROOT_MOUNT"] = "/root-mount" if distinct else "/source-mount"
                self.environment["TEST_CONTEXT_MOUNT"] = "/context-mount" if distinct else "/source-mount"
                entries = self.run_make(
                    "build-local-image", f"LOCAL_SOURCE_DIR={source}", "LOCAL_OUTPUT_IMAGE=envuser/test:model",
                )
                lines = self.last_output.splitlines()
                headings = {
                    "Checking free disk space before grouping model files",
                    "Disk usage after build step",
                    "Checking free disk space before building image envuser/test:model",
                    "Disk capacity after moving or copying layer files, before commit:",
                    "Disk capacity after commit, before removing the container:",
                }
                checks = [lines[index + 1] for index, line in enumerate(lines) if line in headings]
                root_check = f"Command: df -h {source}" + (f" {self.root}" if distinct else "")
                context_check = f"Command: df -h {source}" + (f" {context}" if distinct else "")
                self.assertEqual(
                    checks, [
                        root_check, context_check, root_check, context_check,
                        context_check, context_check, context_check,
                    ],
                )
                self.assertIn("Build directory usage:", self.last_output)
                self.assertNotIn("Model source size:", self.last_output)
                self.assertNotIn("Build context size:", self.last_output)
                usage = [entry["args"] for entry in entries if entry["tool"] == "du"]
                self.assertEqual(usage, [["-hd1", "--", str(self.root / "build")]] * 3)

    def test_hf_and_drive_use_commits_without_environment_or_entrypoint_changes(self) -> None:
        for kind in ("hf", "gdrive"):
            with self.subTest(kind=kind):
                if kind == "hf":
                    self.run_make("pull-hf2local", "HF_REPO=owner/model")
                    entries = self.run_make(
                        "build-hf-image", "HF_REPO=owner/model", "CLEANUP_LOCAL_FILES=true"
                    )
                    source = self.root / "build/hf/model"
                    self.assertTrue((source / ".cache/huggingface/metadata").exists())
                else:
                    self.run_make("pull-gdrive2local", "GDRIVE_FILE_ID=drive-id")
                    entries = self.run_make(
                        "build-gdrive-image", "GDRIVE_FILE_ID=drive-id", "CLEANUP_LOCAL_FILES=true"
                    )
                    source = self.root / "build/gdrive/drive-id"
                creates = [e for e in entries if e["tool"] == "docker" and e["args"][0] == "create"]
                commits = [e for e in entries if e["tool"] == "docker" and e["args"][0] == "commit"]
                self.assertEqual(len(creates), 1)
                self.assertEqual(len(commits), 1)
                self.assertEqual(creates[0]["mounts"]["/layer-builder/source"], str(source))
                if kind == "hf":
                    self.assertFalse((source.parent / ".build" / "source").exists())
                    self.assertEqual(
                        creates[0]["mounts"]["/layer-builder/manifest"],
                        str(source.parent / ".build" / "layer-00.txt"),
                    )
                    self.assertNotIn(".cache/huggingface/metadata", creates[0]["paths"])
                    self.assertIn(".cache/payload", creates[0]["paths"])
                else:
                    workspace = source.parent / ".build"
                    self.assertEqual(
                        creates[0]["mounts"]["/layer-builder/manifest"],
                        str(workspace / "layer-00.txt"),
                    )
                    self.assertFalse((workspace / "source").exists())
                changes = [value for index, value in enumerate(commits[0]["args"])
                           if index and commits[0]["args"][index - 1] == "--change"]
                self.assertEqual(len(changes), 1)
                self.assertTrue(changes[0].startswith("CMD "))
                self.assertEqual(json.loads(changes[0][4:])[-1],
                                 "/hf_hub/model" if kind == "hf" else "/data")
                self.assertNotIn("--entrypoint", creates[0]["args"])
                self.assertFalse(any(e["args"][:2] == ["buildx", "build"] for e in entries))
                self.assertFalse(any(source.glob("*.bin")))
                self.assertFalse(any(e["tool"] == "docker" and e["args"][0] == "push" for e in entries))

    def test_hf_reuses_custom_workspace_across_models(self) -> None:
        work_dir = self.root / "build/custom-hf"
        workspace = work_dir / ".build"
        for model in ("first", "second"):
            self.run_make("pull-hf2local", f"HF_REPO=owner/{model}")
            if model == "second":
                (workspace / "stale").write_text("remove")
            entries = self.run_make(
                "build-hf-image", f"HF_REPO=owner/{model}", f"HF_WORK_DIR={work_dir}",
            )
            create = next(entry for entry in entries if entry["tool"] == "docker"
                          and entry["args"][0] == "create")
            self.assertEqual(
                create["mounts"]["/layer-builder/manifest"], str(workspace / "layer-00.txt"),
            )
        self.assertFalse((workspace / "stale").exists())
        self.assertTrue((self.root / "build/hf/first/weights.bin").exists())
        self.assertTrue((self.root / "build/hf/second/weights.bin").exists())

    def test_gdrive_cleans_owned_workspace(self) -> None:
        work_dir = self.root / "drive-work"
        workspace = work_dir / ".build"
        outside = self.root / "outside"
        outside.mkdir()
        (outside / "data").write_text("keep")
        for file_id in ("first", "second"):
            self.run_make("pull-gdrive2local", f"GDRIVE_FILE_ID={file_id}")
            if file_id == "second":
                (workspace / "stale").mkdir()
                (workspace / "stale/data").write_text("remove")
                (workspace / "link").symlink_to(outside, target_is_directory=True)
            entries = self.run_make(
                "build-gdrive-image", f"GDRIVE_FILE_ID={file_id}", f"GDRIVE_WORK_DIR={work_dir}",
            )
            create = next(entry for entry in entries if entry["tool"] == "docker"
                          and entry["args"][0] == "create")
            self.assertEqual(
                create["mounts"]["/layer-builder/manifest"],
                str(work_dir / ".build/layer-00.txt"),
            )
        self.assertFalse((workspace / "stale").exists())
        self.assertFalse((workspace / "link").exists())
        self.assertEqual((outside / "data").read_text(), "keep")

    def test_gdrive_refuses_to_clean_unowned_workspace(self) -> None:
        self.run_make("pull-gdrive2local", "GDRIVE_FILE_ID=drive-id")
        workspace = self.root / "build/gdrive/.build"
        workspace.mkdir()
        sentinel = workspace / "user-data"
        sentinel.write_text("keep")
        self.run_make("build-gdrive-image", "GDRIVE_FILE_ID=drive-id", success=False)
        self.assertIn("unowned build files", self.last_output)
        self.assertEqual(sentinel.read_text(), "keep")

    def test_gdrive_failed_build_can_be_retried(self) -> None:
        self.run_make("pull-gdrive2local", "GDRIVE_FILE_ID=drive-id")
        self.environment["TEST_DOCKER_FAIL"] = "1"
        self.run_make("build-gdrive-image", "GDRIVE_FILE_ID=drive-id", success=False)
        workspace = self.root / "build/gdrive/.build"
        self.assertFalse((workspace / ".commit-build.json").exists())
        self.assertIn("Build interrupted.", self.last_output)
        self.environment.pop("TEST_DOCKER_FAIL")
        self.run_make("build-gdrive-image", "GDRIVE_FILE_ID=drive-id")
        self.assertFalse((workspace / ".commit-build.json").exists())
        self.assertTrue((workspace / "layer-00.txt").is_file())

    def test_gdrive_does_not_clean_locked_workspace(self) -> None:
        import fcntl

        self.run_make("pull-gdrive2local", "GDRIVE_FILE_ID=drive-id")
        workspace = self.root / "build/gdrive/.build"
        workspace.mkdir()
        (workspace / ".layered-image-workspace").write_text("layered-image-workspace\n")
        sentinel = workspace / "stale"
        sentinel.write_text("keep until unlocked")
        descriptor = os.open(workspace, os.O_RDONLY)
        try:
            fcntl.flock(descriptor, fcntl.LOCK_EX)
            self.run_make("build-gdrive-image", "GDRIVE_FILE_ID=drive-id", success=False)
            self.assertIn("workspace is already in use", self.last_output)
            self.assertEqual(sentinel.read_text(), "keep until unlocked")
        finally:
            os.close(descriptor)

    def test_model_services_default_to_ten_gb_layers(self) -> None:
        source = self.root / "large-model"
        source.mkdir()
        with (source / "weights.bin").open("wb") as stream:
            stream.truncate(10_000_000_001)
        for target, variables in (
            ("build-hf-image", ("HF_REPO=owner/model", f"HF_LOCAL_DIR={source}")),
            ("build-gdrive-image", ("GDRIVE_FILE_ID=drive-id", f"GDRIVE_LOCAL_DIR={source}")),
            ("build-local-image", (f"LOCAL_SOURCE_DIR={source}", "LOCAL_OUTPUT_IMAGE=envuser/test:model")),
        ):
            with self.subTest(target=target):
                entries = self.run_make(target, *variables, success=False)
                self.assertIn("exceeding the 10000000000-byte layer limit", self.last_output)
                self.assertFalse(any(entry["tool"] == "docker" and entry["args"][0] == "create"
                                     for entry in entries))

    def test_direct_service_defaults_to_ten_gb_layers(self) -> None:
        source = self.root / "large-model"
        source.mkdir()
        with (source / "weights.bin").open("wb") as stream:
            stream.truncate(10_000_000_001)
        script = self.root / "container-services/copy-local-files/scripts/run.sh"
        environment = dict(
            self.environment, ROOT_DIR=str(self.root), LOCAL_SOURCE_DIR=str(source),
            LOCAL_OUTPUT_IMAGE="envuser/test:model", PUSH="false",
        )
        self.log.write_text("")
        result = subprocess.run(["bash", str(script), "build"], env=environment, capture_output=True, text=True)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("exceeding the 10000000000-byte layer limit", result.stdout + result.stderr)

    def test_local_commits_in_order_and_retains_sources_by_default(self) -> None:
        source = self.root / "offline"
        source.mkdir()
        for name in ("a.bin", "b.bin"):
            (source / name).write_bytes(b"123456")
        entries = self.run_make(
            "build-local-image", f"LOCAL_SOURCE_DIR={source}", "LOCAL_OUTPUT_IMAGE=envuser/test:model",
            "LAYER_BYTES=6", "PUSH=true",
        )
        docker = [e for e in entries if e["tool"] == "docker"]
        self.assertEqual([e["args"][0] for e in docker],
                         ["create", "start", "exec", "stop", "commit", "rm",
                          "create", "start", "exec", "stop", "commit", "rm", "tag"])
        self.assertTrue((source / "a.bin").exists())
        self.assertTrue((source / "b.bin").exists())
        creates = [e for e in docker if e["args"][0] == "create"]
        self.assertEqual([e["paths"] for e in creates], [["a.bin"], ["b.bin"]])
        self.assertIn("sha256:" + "1" * 64, creates[1]["args"])

    def test_hf_push_partition_defaults_and_overrides(self) -> None:
        source = self.root / "hf-model"
        source.mkdir()
        for name in ("a.bin", "b.bin", "c.bin"):
            (source / name).write_bytes(b"123456")
        for variables, expected in (
            ((), ["envuser/test:model.00", "envuser/test:model.01"]),
            (("PARTITION_IMAGES=false",), ["envuser/test:model"]),
            (("LAYERS_PER_IMAGE=1",), [
                "envuser/test:model.00", "envuser/test:model.01", "envuser/test:model.02",
            ]),
        ):
            with self.subTest(variables=variables):
                entries = self.run_make(
                    "push-hf2hub", "HF_REPO=owner/model", f"HF_LOCAL_DIR={source}",
                    "LAYER_BYTES=6", *variables,
                )
                docker = [e["args"] for e in entries if e["tool"] == "docker"]
                self.assertEqual([args[-1] for args in docker if args[0] == "push"], expected)
                self.assertEqual(
                    [args[-1] for args in docker if args[0] == "rmi"],
                    expected if len(expected) > 1 else [],
                )
        self.environment["PARTITION_IMAGES"] = "false"
        self.environment["LAYERS_PER_IMAGE"] = "1"
        entries = self.run_make(
            "push-hf2hub", "HF_REPO=owner/model", f"HF_LOCAL_DIR={source}", "LAYER_BYTES=6",
        )
        self.assertEqual(
            [e["args"][-1] for e in entries if e["tool"] == "docker" and e["args"][0] == "push"],
            ["envuser/test:model"],
        )

    def test_partition_push_failure_allows_retry(self) -> None:
        source = self.root / "offline"
        source.mkdir()
        for name in ("a.bin", "b.bin", "c.bin"):
            (source / name).write_bytes(b"123456")
        self.environment["TEST_FAIL_TAG_SUFFIX"] = ".01"
        entries = self.run_make(
            "push-local2hub", f"LOCAL_SOURCE_DIR={source}", "LOCAL_OUTPUT_IMAGE=envuser/test:model",
            "LAYER_BYTES=6", "PARTITION_IMAGES=true", "LAYERS_PER_IMAGE=1",
            "CLEANUP_LOCAL_FILES=true", success=False,
        )
        pushes = [e["args"][-1] for e in entries if e["tool"] == "docker" and e["args"][0] == "push"]
        self.assertEqual(pushes, ["envuser/test:model.00", "envuser/test:model.01"])
        self.assertEqual(
            [e["args"] for e in entries if e["tool"] == "docker" and e["args"][0] == "rmi"],
            [["rmi", "envuser/test:model.00"]],
        )
        self.assertEqual([p.name for p in source.iterdir()], ["c.bin"])
        state = self.root / "build/local/.commit-build.json"
        self.assertFalse(state.exists())
        state.write_text("previous build data")
        self.run_make(
            "build-local-image", f"LOCAL_SOURCE_DIR={source}", "LOCAL_OUTPUT_IMAGE=envuser/test:model",
        )
        self.assertFalse(state.exists())

    def test_commit_failure_after_move_retains_container(self) -> None:
        source = self.root / "offline"
        source.mkdir()
        (source / "a.bin").write_bytes(b"abcdef")
        self.environment["TEST_DOCKER_FAIL_COMMIT"] = "1"
        entries = self.run_make(
            "build-local-image", f"LOCAL_SOURCE_DIR={source}", "LOCAL_OUTPUT_IMAGE=envuser/test:model",
            "CLEANUP_LOCAL_FILES=true", success=False,
        )
        self.assertFalse((source / "a.bin").exists())
        create = next(entry for entry in entries if entry["tool"] == "docker" and entry["args"][0] == "create")
        container = create["args"][2]
        self.assertTrue(container.startswith("model-layer-"))
        self.assertFalse((self.root / "build/local/.commit-build.json").exists())
        self.assertEqual((self.root / "fake-image" / container / "a.bin").read_bytes(), b"abcdef")
        self.assertFalse(any(e["tool"] == "docker" and e["args"][0] == "rm" for e in entries))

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






    def test_local_defaults_retain_downloads_and_manifests(self) -> None:
        self.run_make("pull-hf2local", "HF_REPO=owner/model")
        self.run_make("push-hf2hub", "HF_REPO=owner/model", "PUSH=false")
        run = self.root / "build/hf/.build"
        self.assertFalse((run / "source").exists())
        self.assertTrue((self.root / "build/hf/model/weights.bin").exists())
        self.assertTrue((run / "layer-00.txt").exists())


    def test_failed_build_retains_files_even_when_cleanup_enabled(self) -> None:
        self.run_make("pull-hf2local", "HF_REPO=owner/model")
        self.environment["TEST_DOCKER_FAIL"] = "1"
        self.run_make(
            "push-hf2hub", "HF_REPO=owner/model", "PUSH=false",
            "CLEANUP_LOCAL_FILES=true", success=False,
        )
        run = self.root / "build/hf/.build"
        self.assertFalse((run / "source").exists())
        self.assertTrue((self.root / "build/hf/model/weights.bin").exists())
        self.assertTrue((run / "layer-00.txt").exists())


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

    def test_workflows_free_disk_before_installing_and_building(self) -> None:
        cleanup = "      - name: Free disk space for model files\n        run: |\n"
        for tool in ("sudo", "df"):
            script = self.root / "bin" / tool
            script.write_text(TOOL_STUB)
            script.chmod(0o755)
        for path in (REPOSITORY / ".github/workflows").glob("*.yml"):
            with self.subTest(workflow=path.name):
                workflow = path.read_text()
                steps = workflow.split("      - name:")
                self.assertTrue(steps[1].startswith(" Checkout\n"))
                self.assertTrue(steps[2].startswith(" Free disk space for model files\n"))
                self.assertLess(workflow.index(cleanup), workflow.index("          make "))
                commands = workflow.split(cleanup, 1)[1].split("\n      - name:", 1)[0]
                commands = "\n".join(
                    line.removeprefix("          ") for line in commands.splitlines()
                )
                self.log.write_text("")
                result = subprocess.run(
                    ["bash", "-e", "-c", commands], env=dict(self.environment, TMPDIR=str(self.root)),
                    capture_output=True, text=True,
                )
                self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
                entries = [json.loads(line) for line in self.log.read_text().splitlines()]
                expected_tools = ["df", "sudo"]
                if path.name == "push-hf-models-to-dockerhub.yml":
                    expected_tools.append("sudo")
                expected_tools.extend(("docker", "df"))
                self.assertEqual([entry["tool"] for entry in entries], expected_tools)
                self.assertEqual(entries[1]["args"], [
                    "rm", "-rf", "/usr/share/dotnet", "/usr/local/lib/android",
                    "/opt/ghc", "/opt/hostedtoolcache/CodeQL",
                    *(
                        ["/usr/lib/jvm", "/usr/local/share/powershell", "/usr/local/share/boost"]
                        if path.name == "push-hf-models-to-dockerhub.yml" else []
                    ),
                ])
                if path.name == "push-hf-models-to-dockerhub.yml":
                    self.assertEqual(entries[2]["args"], ["apt-get", "clean"])
                docker_entry = entries[-2]
                self.assertEqual(docker_entry["args"], ["system", "prune", "--all", "--force"])

    def test_hf_workflow_defaults_model_layers_to_ten_gb(self) -> None:
        workflow = (REPOSITORY / ".github/workflows/push-hf-models-to-dockerhub.yml").read_text()
        partition = workflow.split("      partition_images:\n", 1)[1].split("      layer_max_size_gb:", 1)[0]
        self.assertIn("default: false", partition)
        block = workflow.split("      layer_max_size_gb:\n", 1)[1].split("      layers_per_image:", 1)[0]
        self.assertIn('description: "Maximum file-data size per layer in decimal GB"', block)
        self.assertIn('default: "10"', block)
        step = workflow.split("      - name: Copy Hugging Face Model\n", 1)[1]
        environment = step.split("        run: |", 1)[0]
        self.assertIn(
            "PARTITION_IMAGES: \"${{ github.event_name != 'workflow_dispatch' && 'false' || format('{0}', inputs.partition_images) }}\"",
            environment,
        )
        self.assertIn("LAYER_BYTES: \"${{ inputs.layer_max_size_gb || '10' }}000000000\"", environment)

    def test_gdrive_workflow_exposes_partitioning_inputs(self) -> None:
        workflow = (REPOSITORY / ".github/workflows/push-g-drive-files-to-dockerhub.yml").read_text()
        inputs, jobs = workflow.split("\njobs:", 1)
        for name, kind, default in (
            ("partition_images", "boolean", "false"),
            ("layer_max_size_gb", "string", '"10"'),
            ("layers_per_image", "string", '"2"'),
        ):
            with self.subTest(input=name):
                block = re.split(r"\n {6}\S", inputs.split(f"      {name}:\n", 1)[1], maxsplit=1)[0]
                self.assertIn(f"type: {kind}", block)
                self.assertIn(f"default: {default}", block)
        environment = jobs.split("      - name: Copy Google Drive Files\n", 1)[1].split("        run: |", 1)[0]
        self.assertIn(
            "PARTITION_IMAGES: \"${{ github.event_name != 'workflow_dispatch' && 'false' || format('{0}', inputs.partition_images) }}\"",
            environment,
        )
        self.assertIn("LAYERS_PER_IMAGE: \"${{ inputs.layers_per_image || '2' }}\"", environment)
        self.assertIn("LAYER_BYTES: \"${{ inputs.layer_max_size_gb || '10' }}000000000\"", environment)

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
        workspace.mkdir(parents=True)
        sentinel = workspace / "user-data"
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

    def test_workspace_refuses_unowned_source_directory(self) -> None:
        source = self.root / "offline"
        source.mkdir()
        (source / "weights.bin").write_bytes(b"weights")
        unrelated = self.root / "build/local/source"
        unrelated.mkdir(parents=True)
        sentinel = unrelated / "user-data"
        sentinel.write_text("keep")
        self.run_make(
            "build-local-image", f"LOCAL_SOURCE_DIR={source}", "LOCAL_OUTPUT_IMAGE=envuser/test:model",
            success=False,
        )
        self.assertIn("unowned build files", self.last_output)
        self.assertEqual(sentinel.read_text(), "keep")

    def test_workspace_cleanup_does_not_follow_symlinks(self) -> None:
        source = self.root / "offline"
        source.mkdir()
        (source / "weights.bin").write_bytes(b"weights")
        variables = [f"LOCAL_SOURCE_DIR={source}", "LOCAL_OUTPUT_IMAGE=envuser/test:model"]
        self.run_make("build-local-image", *variables)
        link = self.root / "build/local/stale-link"
        link.symlink_to(source, target_is_directory=True)
        self.run_make("build-local-image", *variables)
        self.assertFalse(link.is_symlink())
        self.assertEqual((source / "weights.bin").read_bytes(), b"weights")



if __name__ == "__main__":
    unittest.main()
