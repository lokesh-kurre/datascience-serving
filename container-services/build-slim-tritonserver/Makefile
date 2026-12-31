ROOT_DIR ?= $(abspath ../..)
-include $(ROOT_DIR)/.env
TRITON_RUNNER ?= $(ROOT_DIR)/container-services/build-slim-tritonserver/scripts/run.sh

TRITON_TAG ?= 24.05
TRITON_ACTION ?= build-and-push
PYTHON ?= python3
DOCKERHUB_USERNAME ?= lokeshkurre
TRITON_BACKENDS ?= python dali onnxruntime tensorrt
TRITON_REPOAGENTS ?=
TRITON_ENABLE_GPU ?= ON
BUILD_DIR ?= $(ROOT_DIR)/build
TMPDIR ?= $(BUILD_DIR)/tmp
PYTHONPYCACHEPREFIX ?= $(TMPDIR)/pycache
TRITON_DOCKERFILE_DIR ?= $(BUILD_DIR)/docker
TRITON_SRC ?= container-services/build-slim-tritonserver/extern/tritonserver
TRITON_FULL_IMAGE ?= nvcr.io/nvidia/tritonserver:$(TRITON_TAG)-py3
TRITON_MIN_IMAGE ?= nvcr.io/nvidia/tritonserver:$(TRITON_TAG)-py3-min
TRITON_OUTPUT_IMAGE ?= $(DOCKERHUB_USERNAME)/tritonserver:$(TRITON_TAG)-py3-slim
TRITON_WRAPPER_IMAGE ?= $(DOCKERHUB_USERNAME)/tritonserver:$(TRITON_TAG)-py3-slim-fastapi
TRITON_SKIP_PULL ?= false
TRITON_VERBOSE ?= false
SOURCE_ACCESS_TOKEN ?=
DOCKERHUB_TOKEN ?=

.EXPORT_ALL_VARIABLES:

.PHONY: help info compose build push-minimal build-fastapi-wrapper push-fastapi-wrapper build-triton-image build-and-push update-submodule run

help info compose build push-minimal build-fastapi-wrapper push-fastapi-wrapper build-triton-image build-and-push update-submodule:
	@bash "$(TRITON_RUNNER)" "$@"

run:
	@bash "$(TRITON_RUNNER)" "$(TRITON_ACTION)"
