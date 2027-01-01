ROOT_DIR ?= $(abspath ../..)
-include $(ROOT_DIR)/.env

HF_REPO ?=
HF_TOKEN ?=
HF_DRY_RUN ?= false
DOCKERHUB_USERNAME ?= lokeshkurre
DOCKERHUB_TOKEN ?=
HF_OUTPUT_IMAGE ?= $(DOCKERHUB_USERNAME)/test:$(notdir $(HF_REPO))
BUILD_DIR ?= $(ROOT_DIR)/build
TMPDIR ?= $(BUILD_DIR)/tmp
PYTHONPYCACHEPREFIX ?= $(TMPDIR)/pycache
HF_WORK_DIR ?= $(BUILD_DIR)/hf
HF_LOCAL_DIR ?= $(BUILD_DIR)/hf/$(notdir $(HF_REPO))
PYTHON ?= python3
PUSH ?= true
CLEANUP_LOCAL_FILES ?= false
PARTITION_IMAGES ?= false
LAYERS_PER_IMAGE ?= 3
LAYER_BYTES ?= 10000000000

.EXPORT_ALL_VARIABLES:

.PHONY: help run pull-local build-hf-image
help:
	@echo "make push-hf2hub HF_REPO=google-bert/bert-base-uncased"
	@echo "Build only: make build-hf-image (existing HF_LOCAL_DIR; no download or publishing)"
	@echo "Optional: HF_TOKEN HF_OUTPUT_IMAGE HF_LOCAL_DIR HF_WORK_DIR PUSH=false CLEANUP_LOCAL_FILES=true"
	@echo "Download only: make pull-hf2local HF_REPO=owner/model HF_LOCAL_DIR=/path/to/files"
	@echo "Preview only: make pull-hf2local HF_REPO=owner/model HF_DRY_RUN=true"

run:
	@bash "$(ROOT_DIR)/container-services/copy-hf-model/scripts/run.sh"

build-hf-image:
	@bash "$(ROOT_DIR)/container-services/copy-hf-model/scripts/run.sh" build

pull-local:
	@bash "$(ROOT_DIR)/container-services/copy-hf-model/scripts/run.sh" pull-local
