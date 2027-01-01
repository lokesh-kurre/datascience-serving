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

Use Bash, Make, Python 3.10+, and Docker.
Install `huggingface_hub` (the `hf` CLI) for Hugging Face downloads, `gdown` for
Google Drive, and Skopeo for external image mirroring. Triton builds also require
Git, access to NGC, and sufficient disk space.
The installed `hf` CLI must support `hf download --dry-run`.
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
make pull-hf2local HF_REPO=google-bert/bert-base-uncased HF_DRY_RUN=true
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
Before downloading, `pull-hf2local` runs `hf download --dry-run` against the
same local directory to show download sizes and existing-file status. If the
preview fails, the download does not start. Set `HF_DRY_RUN=true` for a preview
without downloading model files. The CLI may still create local cache metadata.
Layer manifests are generated from the downloaded local files at build time,
not from the preview's rounded or missing sizes.

## Model Images

These settings apply to HF, Google Drive, and offline model-image commands:

| Setting | Default | Purpose |
| --- | --- | --- |
| `PUSH` | `true` | Push images; `false` loads them locally; build targets force `false` |
| `CLEANUP_LOCAL_FILES` | `false` | Delete original files immediately after each file is moved into a container |
| `LAYER_BYTES` | `10000000000` | Maximum file-data bytes per model layer |
| `PARTITION_IMAGES` | `false` | Split model layers across sequenced images |
| `LAYERS_PER_IMAGE` | `3` | Maximum model-data layers per partitioned image |
| `BUILD_DIR` | Root `build/` | Downloads, staging, manifests, and temporary files |

`push-hf2hub` defaults to `PARTITION_IMAGES=true` and `LAYERS_PER_IMAGE=2`.
Environment, `.env`, and command-line settings override these defaults; use
`PARTITION_IMAGES=false` for a single image. The Hugging Face and Google Drive
workflows expose `partition_images` (default `false`), `layers_per_image`
(default `2`), and `layer_max_size_gb` (default `10` decimal GB) inputs.
All parts must be collected for a complete dataset when partitioning is enabled.
After each partition is pushed, its local tag is removed and dangling images
are pruned before the next partition starts. The tagged `python:3.10` base stays
cached. Unpartitioned images and partitions built without pushing stay local.
All generated image tags are listed in `GITHUB_STEP_SUMMARY` when available.

Override names with `HF_OUTPUT_IMAGE`, `GDRIVE_OUTPUT_IMAGE`, or `LOCAL_OUTPUT_IMAGE`
for offline files. `HF_LOCAL_DIR` and `GDRIVE_LOCAL_DIR` select the persistent
download directories used by both pull and build/push commands.
Repositories with the same basename share this default local folder; override
`HF_LOCAL_DIR` to keep them separate. Existing downloads are not moved automatically.
HF images also use the basename under `/hf_hub`.
Offline `LOCAL_DESTINATION_DIR` defaults to `/data`. Relative offline source
paths resolve from the repository root. Google Drive single files use their file
ID as the filename; local Make runs may override it with `GDRIVE_FILE_NAME`.
Staging directories can be overridden with `HF_WORK_DIR`, `GDRIVE_WORK_DIR`,
and `LOCAL_WORK_DIR`.
Builds reuse `HF_WORK_DIR/.build`,
`GDRIVE_WORK_DIR/.build`, or `LOCAL_WORK_DIR`, without random run
directories. Generated staging is refreshed on each build, while downloads stay
in their local source directories. A lock prevents concurrent builds from
overwriting the same workspace; overlapping sources and unowned workspaces are
rejected. The workspace is cleared before each build and layer manifests are
written directly into it. Build usage reports show each immediate child of
`BUILD_DIR`; custom source or workspace paths outside it are not included.
Hugging Face and Google Drive builds each share one `.build` workspace across
models or file IDs, respectively. Older `.images` workspaces are not removed
automatically.

Downloads finish before grouping. The helpers create JSON-lines `layer-XX.txt`
manifests and mount the original source directory directly, without staging
model files. Files are considered in natural path order and placed in the first
layer with enough space, so layer order may not strictly follow path order.
The output reports each layer's file count and approximate decimal GB to three
decimal places, alongside its exact byte count.
Each layer runs in a container with host bind mounts and
is committed before the next layer. With cleanup enabled, each file is moved
into the container and removed from the source directory immediately.
Otherwise files are copied and retained. Moves, copies, and deletions are logged.
An unpartitioned image contains all files directly in the destination directory;
each partition contains only its assigned files. No Dockerfile, model build
context, or runtime merging is required.
Images retain the base image's environment and entrypoint. Their default
command lists the destination directory.
Hugging Face download metadata under `.cache/huggingface` is excluded from images
but retained locally, including when cleanup is enabled. `HF_XET_CACHE` is a
persistent download cache; builds do not create a per-run Xet cache.
Google Drive cache files are included.

Files larger than `LAYER_BYTES`, symlinks, and empty sources are rejected.
The limit measures file data, not compressed registry blob size. Docker must
have access to the local workspace and downloads through bind mounts.
Workflows print disk capacity before each Make command. Authentication
commands and tokens are not printed.

The Hugging Face and Google Drive workflows enable cleanup to save runner disk
space; after a failure, start a new workflow run to download the files again.
Local commands retain source files by default.

**When enabled, cleanup moves source files before the build or push succeeds.**
Moved files are not restored on failure. Cross-filesystem moves and Docker may
require additional disk space; Docker may use a different filesystem.
Local retries clear the workspace automatically. A failed build may leave
containers or intermediate images behind; a failed push leaves the image locally.
HF download metadata and Xet cache are retained.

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

With cleanup enabled, files are deleted as each layer is moved, before its
image is committed or pushed. If a later part fails, earlier parts may already
be pushed. There is no automatic resume; retain sources for repeatable offline runs.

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
The model publishing workflows default to a 10 GB layer cap and clear unused
runner software to reduce peak disk usage while packaging large models.

Run `make test` for layer preparation, commit, and service-orchestration tests.
See [CHANGELOG.md](CHANGELOG.md) for changes.
