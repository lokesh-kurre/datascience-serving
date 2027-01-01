ROOT_DIR ?= $(abspath ../..)
-include $(ROOT_DIR)/.env

GDRIVE_FILE_ID ?=
GDRIVE_FILE_NAME ?= $(GDRIVE_FILE_ID)
GDRIVE_IS_FOLDER ?= false
DOCKERHUB_USERNAME ?= lokeshkurre
DOCKERHUB_TOKEN ?=
GDRIVE_OUTPUT_IMAGE ?= $(DOCKERHUB_USERNAME)/test:gdrive-$(GDRIVE_FILE_ID)
BUILD_DIR ?= $(ROOT_DIR)/build
TMPDIR ?= $(BUILD_DIR)/tmp
PYTHONPYCACHEPREFIX ?= $(TMPDIR)/pycache
GDRIVE_WORK_DIR ?= $(BUILD_DIR)/gdrive
GDRIVE_LOCAL_DIR ?= $(BUILD_DIR)/gdrive/$(GDRIVE_FILE_ID)
PYTHON ?= python3
PUSH ?= true
CLEANUP_LOCAL_FILES ?= false
PARTITION_IMAGES ?= false
LAYERS_PER_IMAGE ?= 3
LAYER_BYTES ?= 10000000000

.EXPORT_ALL_VARIABLES:

.PHONY: help run build-gdrive-image pull-local
help:
	@echo "make push-gdrive2hub GDRIVE_FILE_ID=your-file-id GDRIVE_IS_FOLDER=false"
	@echo "Build only: make build-gdrive-image (existing GDRIVE_LOCAL_DIR; no download or publishing)"
	@echo "Download only: make pull-gdrive2local GDRIVE_FILE_ID=your-file-id"
	@echo "Optional: GDRIVE_FILE_NAME GDRIVE_OUTPUT_IMAGE GDRIVE_LOCAL_DIR GDRIVE_WORK_DIR PUSH=false CLEANUP_LOCAL_FILES=true"

run:
	@bash "$(ROOT_DIR)/container-services/copy-gdrive-files/scripts/run.sh"

build-gdrive-image:
	@bash "$(ROOT_DIR)/container-services/copy-gdrive-files/scripts/run.sh" build

pull-local:
	@bash "$(ROOT_DIR)/container-services/copy-gdrive-files/scripts/run.sh" pull-local
