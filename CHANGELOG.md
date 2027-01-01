# Changelog

All notable changes to this project are documented here.
The format follows [Keep a Changelog](https://keepachangelog.com/en/1.1.0/).
`Unreleased` collects changes until they are published in a tagged release.

## Unreleased

### Added

- `pull-gdrive2local` and `GDRIVE_LOCAL_DIR` for persistent Google Drive downloads.
- Build-only commands: `build-hf-image`, `build-gdrive-image`, `build-local-image`,
  and `build-triton-image`. Images are loaded/built locally without publication.
- Shared service Makefiles and Bash runners for external images, Google Drive,
  Hugging Face, offline files, and slim Triton builds.
- `sample.env` documenting all supported configuration settings with empty
  credentials and defaults grouped by service.
- Model-data layers capped at 20 GB by default, JSON-lines `layer-XX.txt`
  manifests, and generated bind-mounted Dockerfile copy steps.
- Optional image partitioning with sequenced tags (`.00`, `.01`, ...), configurable
  layers per image, and independent pushing of each part.
- Opt-in local source/staging cleanup after successful image export. Workflows
  enable cleanup; the HF workflow enables configurable image partitioning.

### Changed

- `push-hf2hub` defaults to partitioning with two layers per image. Pushed
  partitions are removed locally and dangling images pruned immediately, while
  the tagged Python base stays cached. Step summaries list each generated tag.
- HF image manifests reference the download directory directly, without
  hard-linked staging; Google Drive and offline builds already do so.
- HF, Drive, and offline image builds reuse locked, stable workspaces instead of
  random run directories, while protecting original sources during staging refresh.
- Each image/partition retains its own Dockerfile, including after cleanup.
  Builds print Dockerfiles and manifests and log copied paths.
- Model-image operations label disk checks and other major commands with their
  purpose before execution, without logging authentication tokens.
- GitHub workflows print `df -h` disk capacity before each Make command.
- Model builds use metadata-only main contexts and separate named BuildKit
  contexts for selected layers, keeping model payloads out of the main context.
- HF local downloads and image directories use the model basename:
  `build/hf/<model-basename>` and `/hf_hub/<model-basename>`. The full `HF_REPO`
  is still used to download from Hugging Face.
- Root commands use `push-*2hub` names. Individual Triton steps are available
  through `push-triton2hub TRITON_ACTION=<action>` rather than extra root targets.
- Service settings use `HF_`, `GDRIVE_`, `EXTERNAL_`, `LOCAL_`, and `TRITON_`
  prefixes. Update existing configuration to use the names in `sample.env`.
- Workflows invoke the same Make entry points used locally. Every Makefile
  includes the root `.env` and exports overridable configuration.
- Downloads, staging, generated Dockerfiles, and temporary files default to the
  ignored root build directory.
- Triton sources and its wrapper Dockerfile moved into
  `container-services/build-slim-tritonserver`.
- The Triton workflow's default release matches the Makefile default of `24.05`.
- README condensed into a command/configuration guide with a minimal layout and
  no unsupported FastAPI application or runtime-service claims.

### Fixed

- HF and Google Drive build/push commands reuse local downloads instead of
  downloading into a fresh run directory. Workflows pull explicitly before pushing.
- HF download metadata and Xet cache remain local; images exclude download
  metadata, and cleanup removes all packaged hard links after successful export.
- HF commands read `HF_REPO` from the root `.env`, including download-only runs
  without command-line repository arguments.
- Triton composition honors the shared `PYTHON` interpreter setting.
- Offline and Triton image settings no longer share generic output variables.

### Removed

- Redundant root aliases and standalone Triton build/push targets.
- The vLLM model-image workflow and NGC-only sync workflow.
- The Google Drive workflow's filename input; single files use their Drive ID.
- Google Drive archive creation/extraction; packaged files remain under `/data`.
