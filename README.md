# Data Science Serving

Build slim Triton images, mirror external registry images, and package Hugging
Face, Google Drive, or offline files into layered container images.

## Repository Layout

```text
Makefile                 Root commands
container-services/      Service Makefiles, runners, and Triton sources
scripts/                 Shared layering helpers and tests
.github/workflows/       GitHub Actions entry points
build/                   Downloads and generated files (ignored)
CHANGELOG.md             Change history
```

## Setup

Use Bash, Make, Python 3.10+, and Docker. Model-image builds require Docker Buildx.
Install `huggingface_hub` (the `hf` CLI) for Hugging Face downloads, `gdown` for
Google Drive, and Skopeo for external image mirroring. Triton builds also require
Git, access to NGC, and sufficient disk space.
Model-image commands also use `flock` (provided by util-linux on Linux) to protect
reusable build workspaces.

Every Makefile includes the root `.env` and exports its variables. For example:

```makefile
DOCKERHUB_USERNAME ?= your-dockerhub-user
DOCKERHUB_TOKEN ?=
SOURCE_ACCESS_TOKEN ?=
HF_TOKEN ?=
HF_REPO ?= google-bert/bert-base-uncased
```

See [sample.env](sample.env) for all supported settings. Copy it to `.env` for a
new setup, or merge the entries into an existing `.env` without replacing credentials.

This is **Make syntax**, not a shell dotenv file: do not quote values, and escape
literal `$` as `$$`. Command-line assignments override configuration; `?=`
preserves existing environment values. The `.env` file is ignored by Git.
Docker authentication is reused when no token is supplied.
Service settings use `HF_*`, `GDRIVE_*`, `EXTERNAL_*`, `LOCAL_*`, and `TRITON_*`
prefixes. Build controls and registry credentials remain shared.

## Commands

Run commands from the repository root. Image names below use your configured
`DOCKERHUB_USERNAME`.

| Target | Result |
| --- | --- |
| `build-hf-image` / `push-hf2hub` | `USER/test:<model-basename>`, files in `/hf_hub/<model-basename>` |
| `pull-hf2local` | Download only, to `build/hf/<model-basename>` |
| `build-gdrive-image` / `push-gdrive2hub` | `USER/test:gdrive-<file-ID>`, files in `/data` |
| `pull-gdrive2local` | Download only, to `build/gdrive/<file-ID>` |
| `build-local-image` / `push-local2hub` | Package an existing folder into the required `LOCAL_OUTPUT_IMAGE` |
| `push-external2hub` | `USER/external:<last-image-name>-<version>`, all platforms |
| `build-triton-image` / `push-triton2hub` | Update Triton sources and build slim and wrapper images |

```bash
make pull-hf2local HF_REPO=google-bert/bert-base-uncased
make build-hf-image HF_REPO=google-bert/bert-base-uncased
make push-hf2hub HF_REPO=google-bert/bert-base-uncased
make pull-gdrive2local GDRIVE_FILE_ID=your-file-id GDRIVE_IS_FOLDER=true
make push-gdrive2hub GDRIVE_FILE_ID=your-file-id GDRIVE_IS_FOLDER=true
make push-local2hub LOCAL_SOURCE_DIR=/path/to/models LOCAL_OUTPUT_IMAGE=your-user/test:model-A
make push-external2hub EXTERNAL_SOURCE_IMAGE=ghcr.io/owner/image:latest
make push-triton2hub TRITON_TAG=24.05
```

`build-*-image` commands never publish images, even if `PUSH=true` is configured.
HF and Drive build/push commands package existing local downloads without invoking
`hf` or `gdown`. Run the matching pull command first; missing or empty sources fail
instead of triggering another download. Triton builds both images locally without Docker Hub login.
There is no external build target: external images are mirrored, not rebuilt.

Use `make help` for the root targets. Service Makefiles can also be
called directly with `make -C container-services/<service> <target>`.
`pull-hf2local`, `build-hf-image`, and `push-hf2hub` read `HF_REPO` from `.env`
when no command-line value is supplied.

## Model Images

These settings apply to HF, Google Drive, and offline model-image commands:

| Setting | Default | Purpose |
| --- | --- | --- |
| `PUSH` | `true` | Push images; `false` loads them locally; build targets force `false` |
| `CLEANUP_LOCAL_FILES` | `false` | Delete packaged source files and staging after successful build/push |
| `LAYER_BYTES` | `20000000000` | Maximum file-data bytes per model layer |
| `PARTITION_IMAGES` | `false` | Split model layers across sequenced images |
| `LAYERS_PER_IMAGE` | `3` | Maximum model-data layers per partitioned image |
| `BUILD_DIR` | Root `build/` | Downloads, staging, generated Dockerfiles, and temporary files |

Override names with `HF_OUTPUT_IMAGE`, `GDRIVE_OUTPUT_IMAGE`, or `LOCAL_OUTPUT_IMAGE`
for offline files. `HF_LOCAL_DIR` and `GDRIVE_LOCAL_DIR` select the persistent
download directories used by both pull and build/push commands.
Repositories with the same basename share this default local folder; override
`HF_LOCAL_DIR` to keep them separate. Existing downloads are not moved automatically.
HF images also use the basename under `/hf_hub`; `HF_MODEL` contains that basename.
Offline `LOCAL_DESTINATION_DIR` defaults to `/data`; use `/hf_hub/<model-ID>` to also set
the image's `HF_MODEL`. Relative offline source paths resolve from the repository
root. Google Drive single files use their file ID as the filename; local Make
runs may override it with `GDRIVE_FILE_NAME`.
Staging directories can be overridden with `HF_WORK_DIR`, `GDRIVE_WORK_DIR`,
and `LOCAL_WORK_DIR`.
Builds reuse `HF_WORK_DIR/.images/<model-basename>`,
`GDRIVE_WORK_DIR/.images/<file-ID>`, or `LOCAL_WORK_DIR`, without random run
directories. Generated staging is refreshed on each build, while downloads stay
in their local source directories. A lock prevents concurrent builds from
overwriting the same workspace; overlapping sources, symlinks, and unowned
generated paths are rejected.

Each workspace retains `Dockerfile` for a combined image, or `Dockerfile.00`,
`Dockerfile.01`, etc. for partitioned images. Builds print each Dockerfile and its
selected manifests and report included paths during copy steps. Docker may display
cached steps without rerunning their copy logs. Workflows print disk capacity
before each Make command.
Operational steps print their purpose and quoted command before executing,
including disk checks, downloads, grouping, Dockerfile generation, builds, and cleanup.
Authentication commands and tokens are not printed.
Cleanup removes packaged data, not these saved Dockerfiles. The next build
replaces previous generated files. Old `run.*` folders are not deleted automatically.

Downloads finish before grouping. The helpers create JSON-lines
`layer-XX.txt` manifests and a generated Dockerfile. Hard-linked staging avoids
another raw-data copy and requires source and staging on the **same filesystem**.
Each file is copied once into its final destination using read-only BuildKit
mounts; no archive extraction or runtime merging is required for a single image.
The main build context includes only manifests and the generated Dockerfile,
not model payloads or the rest of `build/`. Each selected layer is supplied as a
separate named BuildKit context and bind-mounted into its copy step. Named
contexts still transfer model bytes to the builder; they are not direct host
filesystem mounts or a guarantee of faster builds.
Hugging Face download metadata under `.cache/huggingface` is excluded from images
but retained locally, including when cleanup is enabled. `HF_XET_CACHE` is a
persistent download cache; builds do not create a per-run Xet cache.
Google Drive cache files are included.

Files larger than `LAYER_BYTES`, symlinks, and empty sources are rejected.
The limit measures file data, not compressed registry blob size. Disk capacity
is printed during the operation; downloads, Docker snapshots, and image exports
still require space. Cleanup does not remove Docker images or build cache.

**Cleanup deletes original source files.** It runs only after successful image
export, including pushing when enabled, never during BuildKit copy steps.
Failed builds retain their inputs. GitHub Actions sets cleanup to `true` and
partitioning to `false`; local Make defaults retain files.

### Offline Partitioning

```bash
make push-local2hub LOCAL_SOURCE_DIR=/path/to/models LOCAL_OUTPUT_IMAGE=your-user/test:model-A \
  PARTITION_IMAGES=true LAYERS_PER_IMAGE=3 LAYER_BYTES=20000000000
```

With eight suitably sized layers totaling 150 GB, this produces
`model-A.00`, `model-A.01`, and `model-A.02` with 3, 3, and 2 model-data layers
(approximately 60, 60, and 30 GB). Base-image layers do not count.
Each part contains only its assigned files in the same destination folder;
collect files from **all parts** for a complete dataset.

With cleanup enabled, each successful part is cleaned before the next build.
If a later part fails, earlier parts remain pushed and their sources are already
deleted. There is no automatic resume; retain sources for repeatable offline runs.

## External Images

`push-external2hub` mirrors images without rebuilding them, preserving all platforms.
For example, `ghcr.io/owner/image:latest` becomes `USER/external:image-latest`.
An omitted tag uses `latest`; digest references are unsupported.
Override the destination with `EXTERNAL_OUTPUT_IMAGE` to avoid collisions between
sources sharing the same basename and version. Docker tags cannot contain `=`.

Private sources need `EXTERNAL_SOURCE_USERNAME` and `SOURCE_ACCESS_TOKEN`; NGC infers
`$oauthtoken` as the username when only a token is supplied. Public sources can
use anonymous access. Unlike model builds, mirroring always copies to a registry.

## Triton

The default release is `24.05`, with `python dali onnxruntime tensorrt` backends.
`push-triton2hub` updates the submodule to the selected release and pushes
`USER/tritonserver:<release>-py3-slim` and
`USER/tritonserver:<release>-py3-slim-fastapi`.

Use `TRITON_ACTION` for individual steps without adding more root targets.
Initialize/update the sources first:

```bash
make push-triton2hub TRITON_ACTION=update-submodule TRITON_TAG=24.05
make push-triton2hub TRITON_ACTION=info
make push-triton2hub TRITON_ACTION=compose
make push-triton2hub TRITON_ACTION=build TRITON_BACKENDS='python onnxruntime' TRITON_ENABLE_GPU=OFF
make push-triton2hub TRITON_ACTION=build-fastapi-wrapper
```

`TRITON_ACTION` defaults to `build-and-push`. `build-triton-image` builds both images
without publishing. Other actions include `push-minimal`,
`push-fastapi-wrapper`, and `help`. `compose` generates
`build/docker/Dockerfile.compose`; `build` builds the slim
image. Override names with `TRITON_OUTPUT_IMAGE` and `TRITON_WRAPPER_IMAGE`.
Standalone commands use the currently checked-out sources and existing Docker
authentication. The wrapper adds Python dependencies and s6-overlay, but this
repository does **not** provide a FastAPI application or s6 service definitions.

## GitHub Actions and Validation

The [workflows](.github/workflows/) call the same root Make targets.
Configure the `DOCKERHUB_USERNAME` repository variable and the `DOCKERHUB_TOKEN`
secret. Use `HF_TOKEN` for gated Hugging Face models and `SOURCE_ACCESS_TOKEN`
for private registries/NGC. Prefer secrets over manual token inputs, which are
not automatically masked and may appear in run metadata.

Run `make test` for layer-generation, cleanup, and service-orchestration tests.
See [CHANGELOG.md](CHANGELOG.md) for changes.
