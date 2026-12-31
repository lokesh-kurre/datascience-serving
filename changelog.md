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

### Changed

- GitHub Actions delegates to the same Make entry points used locally.
- All Makefiles include the root `.env`, use overridable defaults, and export
  configuration automatically.
- Downloads, layer staging, temporary files, and Python caches live beneath the
  ignored root build directory.
- Triton sources and the wrapper Dockerfile live under
  `container-services/build-slim-tritonserver`.

### Removed

- The NGC-only sync workflow, replaced by the generic external image mirror.
- Google Drive archive creation and extraction; image contents remain in `/data`.
