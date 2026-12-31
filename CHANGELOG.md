# Changelog

## Unreleased

### Added

- Shared container-service Bash runners and Makefiles for external registry images,
  Google Drive files, Hugging Face models, and slim Triton builds.
- Root Make entry points: `external2hub`, `gdrive2hub`, `hf2hub`, `triton2hub`, and
  `pull-hf2local`.
- Reusable intermediate file layers capped at 20 GB of payload data, JSON-lines
  layer manifests, and generated bind-mounted Dockerfile copy steps.
- `CLEANUP_LOCAL_FILES` control: retain local copies by default and remove only
  successfully built/pushed source files, staged data, and layer manifests when
  enabled. GitHub Actions enables cleanup; failed builds retain their inputs.
- Offline `local2hub` packaging with explicit source, image, and destination.
- Optional `PARTITION_IMAGES`, `LAYERS_PER_IMAGE`, and `LAYER_BYTES` controls to
  produce sequenced image tags (`.00`, `.01`, ...) from consecutive model layers.
- Per-image pushing and cleanup, with filtered build contexts containing only the
  selected layers. Actions explicitly disables image partitioning.

### Changed

- GitHub Actions delegates to the same Make entry points used locally.
- All Makefiles include the root `.env`, use overridable defaults, and export
  configuration automatically.
- Downloads, layer staging, temporary files, and Python caches live beneath the
  ignored root build directory.
- Triton sources and the wrapper Dockerfile live under
  `container-services/build-slim-tritonserver`.

### Removed

- The vLLM model-image build workflow.
- The Google Drive workflow's optional filename input; single files use their
  Drive file ID as the filename.
- The NGC-only sync workflow, replaced by the generic external image mirror.
- Google Drive archive creation and extraction; image contents remain in `/data`.
