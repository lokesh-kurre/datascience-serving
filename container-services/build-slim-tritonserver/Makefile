ROOT_DIR ?= $(abspath ../..)
-include $(ROOT_DIR)/.env
RUNNER ?= $(ROOT_DIR)/container-services/build-slim-tritonserver/scripts/run.sh

TRITON_TAG ?= 24.05
TRITON_ACTION ?= build-and-push
PYTHON ?= python3
DOCKERHUB_USERNAME ?= lokeshkurre
BACKENDS ?= python dali onnxruntime tensorrt
REPOAGENTS ?=
ENABLE_GPU ?= ON
BUILD_DIR ?= $(ROOT_DIR)/build
TMPDIR ?= $(BUILD_DIR)/tmp
PYTHONPYCACHEPREFIX ?= $(TMPDIR)/pycache
DOCKERFILE_DIR ?= $(BUILD_DIR)/docker
TRITON_SRC ?= container-services/build-slim-tritonserver/extern/tritonserver
TRITON_FULL_IMAGE ?= nvcr.io/nvidia/tritonserver:$(TRITON_TAG)-py3
TRITON_MIN_IMAGE ?= nvcr.io/nvidia/tritonserver:$(TRITON_TAG)-py3-min
OUTPUT_IMAGE ?= $(DOCKERHUB_USERNAME)/tritonserver:$(TRITON_TAG)-py3-slim
WRAPPER_IMAGE ?= $(DOCKERHUB_USERNAME)/tritonserver:$(TRITON_TAG)-py3-slim-fastapi
SKIP_PULL ?= false
VERBOSE ?= false
SOURCE_ACCESS_TOKEN ?=
DOCKERHUB_TOKEN ?=

.EXPORT_ALL_VARIABLES:

.PHONY: help info compose build push-minimal build-fastapi-wrapper push-fastapi-wrapper build-and-push update-submodule run

help info compose build push-minimal build-fastapi-wrapper push-fastapi-wrapper build-and-push update-submodule:
	@bash "$(RUNNER)" "$@"

run:
	@bash "$(RUNNER)" "$(TRITON_ACTION)"
