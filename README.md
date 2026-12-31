# Data Science Serving

Template workspace for building and packaging Triton Inference Server images with a minimal backend set, plus an optional FastAPI wrapper service.

## What This Repo Provides

- Minimal Triton image composition using upstream Triton `compose.py`
- Configurable Triton tag and backend list from a single Makefile
- FastAPI + Triton serving template with s6-overlay and s6-rc services
- S3-friendly model repository usage pattern

## Repository Layout

```text
.
├── Makefile
├── scripts/                  ← shared layering helpers and tests
├── container-services/
│   ├── copy-external-image/
│   │   ├── Makefile
│   │   └── scripts/run.sh
│   ├── copy-gdrive-files/
│   │   ├── Makefile
│   │   └── scripts/run.sh
│   ├── copy-hf-model/
│   │   ├── Makefile
│   │   └── scripts/run.sh
│   ├── copy-local-files/
│   │   ├── Makefile
│   │   └── scripts/run.sh
│   └── build-slim-tritonserver/
│       ├── Makefile
│       ├── scripts/run.sh
│       ├── Dockerfile          ← FastAPI wrapper
│       └── extern/tritonserver/
├── build/
│   ├── gdrive/                ← temporary Google Drive downloads and layers
│   ├── hf/                    ← temporary HF downloads; persistent download-only output
│   ├── local/                 ← offline-source image staging
│   ├── tmp/                   ← temporary files from helper programs
│   └── docker/Dockerfile.compose
└── .github/workflows/         ← invokes the same root Make targets
```

## Prerequisites

- Docker
- Python 3
- `gdown` for Google Drive and `huggingface_hub` (the `hf` CLI) for Hugging Face
- Skopeo for copying external multi-platform images
- Network access to pull Triton base images from NGC

## Shared Make Entry Points

The root [Makefile](Makefile) delegates to each service's Makefile and Bash runner.
GitHub Actions calls these same entry points:

```bash
make external2hub SOURCE_IMAGE=ghcr.io/owner/path/image:latest
make gdrive2hub GDRIVE_FILE_ID=<id> GDRIVE_IS_FOLDER=true
make hf2hub REPO_ID=google-bert/bert-base-uncased
make pull-hf2local REPO_ID=google-bert/bert-base-uncased
make triton2hub TRITON_TAG=24.05
make local2hub SOURCE_DIR=/path/to/models OUTPUT_IMAGE=username/test:model-A
```

All Makefiles optionally include the **root** `.env`, use `?=` defaults, and export
variables via `.EXPORT_ALL_VARIABLES:`. Command-line values override `.env` values.
The file uses Make assignment syntax, without shell quoting:

```makefile
DOCKERHUB_USERNAME=lokeshkurre
DOCKERHUB_TOKEN=
SOURCE_ACCESS_TOKEN=
HF_TOKEN=
TRITON_TAG=24.05
BACKENDS=python dali onnxruntime tensorrt
```

Use `?=` instead of `=` inside `.env` if existing environment variables should win.
Escape literal `$` as `$$` in Make assignments. `.env` is ignored by Git.
`BUILD_DIR` defaults to the root `build/` directory, which is also ignored.
Model-image runs use directories beneath `build/gdrive` and `build/hf`.
`CLEANUP_LOCAL_FILES=false` retains downloaded files, manifests, and staging by
default for local runs. Set it to `true` to delete files listed in successfully
built images and their hard-linked staged copies. Actions enables this cleanup.
Cleanup occurs only after the image has finished building (and pushing when
`PUSH=true`): deleting files while BuildKit is copying/snapshotting the context
would be unsafe. Failed builds retain their local files. Unlisted files and
replacement source files are never deleted. `pull-hf2local` retains files under
`build/hf/<model-ID>`; override that location with `HF_LOCAL_DIR`.
Intermediate manifests and generated Dockerfiles are staged at
`build/gdrive/run.<id>/context/` or `build/hf/run.<id>/context/`, including
`layer-00.txt`, subsequent layer lists, and the generated Dockerfile.
Triton uses the same build root, writing `build/docker/Dockerfile.compose`.
All runners export `TMPDIR=build/tmp` (an absolute path rooted in the repository)
so temporary files from Python and other helper programs stay inside `build/`.
Python bytecode caches are redirected to `build/tmp/pycache`.

To build model images locally without publishing, use `PUSH=false`. Image-name
overrides are `EXTERNAL_OUTPUT_IMAGE`, `GDRIVE_OUTPUT_IMAGE`, and `HF_OUTPUT_IMAGE`.
Triton retains `OUTPUT_IMAGE` and `WRAPPER_IMAGE`. Optional source authentication
uses `SOURCE_USERNAME` and `SOURCE_ACCESS_TOKEN`; NGC infers `$oauthtoken`.
Existing Docker authentication is reused when no `DOCKERHUB_TOKEN` is supplied.

Service Makefiles also work directly, for example:

```bash
make -C container-services/copy-gdrive-files run GDRIVE_FILE_ID=<id>
make -C container-services/build-slim-tritonserver compose TRITON_TAG=24.05
make test
```

The descriptive aliases `copy-external-image`, `copy-gdrive-files`, `copy-hf-model`,
and `build-slim-tritonserver` remain available. The old NGC-only sync workflow is
replaced by `external2hub SOURCE_IMAGE=nvcr.io/nvidia/<image>:<version>`.

## Offline Files and Partitioned Model Images

`local2hub` packages an existing `SOURCE_DIR` without downloading anything.
`OUTPUT_IMAGE` is required, and `DESTINATION_DIR` defaults to `/data` (use
`/hf_hub/<model-ID>` to expose `HF_MODEL`). Relative source paths are resolved from
the repository root. Staging uses hard links, so the source
and build directory must be on the same filesystem.

Partitioning defaults to **off**. Enable it locally with:

```bash
make local2hub SOURCE_DIR=/path/to/models OUTPUT_IMAGE=username/test:model-A \
  PARTITION_IMAGES=true LAYERS_PER_IMAGE=3 LAYER_BYTES=20000000000
```

`LAYER_BYTES` limits file-data bytes in each model layer; individual files are not
split. `LAYERS_PER_IMAGE` counts only model-data layers, not base-image layers.
With 150 GB of appropriately sharded files, 20 GB layers and three layers per
image, the output is:

- `username/test:model-A.00`: three layers, up to 60 GB.
- `username/test:model-A.01`: three layers, up to 60 GB.
- `username/test:model-A.02`: the remaining two layers, about 30 GB.

The exact number and fill depend on file sizes. All images use the same standard
destination folder, but each contains only its assigned files; all parts are
needed for the full dataset. The build context includes only the selected part's
manifests and staged directories.

`PUSH=true` (default) pushes every image in order. Use `PUSH=false` to load images
locally. `CLEANUP_LOCAL_FILES=true` removes each successfully built/pushed part's
source files, staged copies, and `layer-XX.txt` files before building the next
part. Cleanup cannot safely happen during individual BuildKit `RUN` steps.
If a later part fails, earlier completed parts remain built/pushed and cleaned;
the failed and remaining parts retain their source files. Automatic resume is
not implemented: retain sources with the default cleanup setting when planning
to rerun the complete image sequence.

These controls also work with `hf2hub` and `gdrive2hub`, but Actions explicitly
sets `PARTITION_IMAGES=false`: online jobs still need to download everything
before grouping. The workflow enables local-file cleanup after successful export.

For example, extract all offline parts into one local folder for deployment:

```bash
set -e
mkdir -p models
for part in 00 01 02; do
  container="$(docker create "username/test:model-A.$part")"
  docker cp "${container}:/data/." ./models/
  docker rm "$container"
done
```

## Build Minimal Triton Image

The root [Makefile](Makefile) composes a slim Triton image from official Triton containers.

1. Show config:

```bash
make info
```

2. Generate composed Dockerfile only:

```bash
make compose
```

3. Build image:

```bash
make build
```

Default output image:
- `lokeshkurre/tritonserver:24.05-py3-slim`

Common overrides:

```bash
make build TRITON_TAG=24.10
make build BACKENDS='python onnxruntime'
make build ENABLE_GPU=OFF
make build OUTPUT_IMAGE=myrepo/tritonserver:24.09-slim
```

## Build FastAPI Wrapper Image

The wrapper Dockerfile is under
[build-slim-tritonserver](container-services/build-slim-tritonserver/Dockerfile).

1. Build wrapper image:

```bash
make build-fastapi-wrapper
```

2. Run wrapper image:

```bash
docker run --rm -p 8080:8080 lokeshkurre/tritonserver:24.05-py3-slim-fastapi
```

Default wrapper image:
- `lokeshkurre/tritonserver:24.05-py3-slim-fastapi`

## Runtime Ports

Minimal Triton image (root Makefile run hint):
- HTTP: 8000
- gRPC: 8001
- Metrics: 8002

FastAPI wrapper template:
- FastAPI: 8080
- Triton HTTP: 9001
- Triton gRPC: 9002
- Triton Metrics: 9090

## Model Repository (Including S3)

Triton can load models from local paths or S3.

Example:

```bash
tritonserver --model-repository=s3://bucket/path
```

Set credentials through environment variables when needed:
- `AWS_ACCESS_KEY_ID`
- `AWS_SECRET_ACCESS_KEY`

## Notes

- `ensemble` is a Triton core backend and is available without explicitly copying it as a plugin backend.
- Compose/build warnings from upstream Triton scripts may appear; most are non-blocking unless Docker build fails.

## Hugging Face Model Images

Run [Build and Push HF Model Image](.github/workflows/push-hf-models-to-dockerhub.yml)
with a model repository ID and, optionally, an access token. The workflow downloads
the model on the runner, [prepares intermediate layers](scripts/prepare_file_layers.py),
then [generates a Dockerfile](scripts/create_layered_dockerfile.py)
with one bind-mounted copy step per batch of at most 20 GB (20,000,000,000 bytes)
of model file data. The workflow prints disk capacity with `df -h` before downloading,
after downloading, and before building.

The generator writes `layer-00.txt`, `layer-01.txt`, and so on in the generated build
context. Each manifest contains one JSON-quoted relative path per line (including
empty directories in the first layer), preserving spaces, backslashes, and newlines
in filenames. Each Dockerfile copy step reads its corresponding manifest.

All layers copy directly into `/hf_hub/<full-model-ID>`, such as
`/hf_hub/google-bert/bert-base-uncased`. The final image exposes this directory via
`MODEL_DIR` and the full model ID via `HF_MODEL`; no runtime merge or reconstruction
is needed. Preparation takes only `--source-dir` and `--context-dir`, with no model
metadata, destination, or cache-filtering options. Manifest paths are relative to
the source directory. Dockerfile generation takes an explicit `--destination-dir`;
the Hugging Face workflow passes `/hf_hub/<model-ID>`. A destination containing
the `hf_hub` path component sets `HF_MODEL` to the model path beneath it.
The Docker image tag still uses the model basename:
`<DOCKERHUB_USERNAME>/test:<model-basename>`.

Batch staging uses hard links on the download filesystem, so it does not duplicate
the downloaded model data. Read-only BuildKit mounts are not included in the image;
each model file is copied into exactly one final image layer. Download metadata
under `.cache/huggingface` is removed by the download step, not by grouping.
Deleting files in a later layer would not reclaim the
space occupied by an earlier layer.

A single file larger than 20 GB fails generation: use a model with smaller weight
shards. Splitting and then reconstructing that file in the image would produce an
oversized layer again. Layer archive metadata adds overhead, and compression changes
transfer sizes, so 20 GB is a file-data cap rather than an exact registry blob size.
The runner still needs space for the download, BuildKit snapshots, and image export;
large models may require a larger or self-hosted runner. Symlinks are rejected.

Run the focused generator tests with:

```bash
make test
```

## Google Drive Model Images

Run [Build and Push GDrive Model Image](.github/workflows/push-g-drive-files-to-dockerhub.yml)
with a `file_id` and `is_folder`. The workflow downloads
files on the runner with `gdown` and uses the same layer generator as Hugging Face:
`layer-XX.txt` manifests, at most 20 GB of file data per copy layer, and hard-linked
staging without another payload copy. Disk capacity is printed before download,
after download, and before build.

The workflow passes `--destination-dir /data` to Dockerfile generation. Files remain under
`/data` in the final image, including any `.cache` files from
Drive. A single-file download uses `file_id` as its filename; a folder
download preserves its contents' relative paths. The image tag remains
`<DOCKERHUB_USERNAME>/test:gdrive-<file_id>`. `FILE_ID`, `FILE_NAME`, and `IS_FOLDER`
remain available as image environment variables; `MODEL_DIR` is `/data`.
No runtime merging is required. Files larger than 20 GB fail explicitly, and the
runner still needs space for downloading and BuildKit snapshots/export.
The equivalent Make parameters are `GDRIVE_FILE_ID` and `GDRIVE_IS_FOLDER`.
Local Make runs can optionally override the filename with `GDRIVE_FILE_NAME`.

## Copy External Images to Docker Hub

Run [Copy External Image to Docker Hub](.github/workflows/copy-external-image-to-dockerhub.yml)
with a fully qualified `source_image` from GHCR, Google (`gcr.io` or Artifact Registry),
NGC (`nvcr.io`), or another Docker-compatible registry. Skopeo copies all image
platforms without rebuilding the image.

The destination is `<DOCKERHUB_USERNAME>/external:<last-image-name>-<version>`:

- `ghcr.io/owner/path/image:latest` becomes `<DOCKERHUB_USERNAME>/external:image-latest`.
- `nvcr.io/nvidia/tritonserver:24.09-py3` becomes `<DOCKERHUB_USERNAME>/external:tritonserver-24.09-py3`.
- Omitting the source tag uses `latest`.

`=` is not allowed in Docker tags, so the separator is `-`. Digest references are
not supported, and generated tags longer than 128 characters fail explicitly.
Images with the same basename and version share the same destination tag.

Configure the `DOCKERHUB_USERNAME` variable and `DOCKERHUB_TOKEN` secret.
Public source images need no source credentials. For private images, supply
`source_username` and the optional `source_access_token` workflow parameter.
The parameter takes precedence over the `SOURCE_ACCESS_TOKEN` repository secret.
Missing values permit anonymous access; partial credentials fail explicitly.
Repository secrets are automatically masked by GitHub. Input tokens are not
automatically masked and may appear in logs or run metadata; prefer repository
secrets for sensitive credentials.
NGC uses the same source token as its API key and infers `$oauthtoken` when no
username is supplied. No separate NGC token is needed. For Google registries, use a registry-supported
username/token pair, such as `oauth2accesstoken` and a valid access token.
