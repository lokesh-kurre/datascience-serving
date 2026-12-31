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
PYTHON ?= python3
PUSH ?= true
CLEANUP_LOCAL_FILES ?= false
PARTITION_IMAGES ?= false
LAYERS_PER_IMAGE ?= 3
LAYER_BYTES ?= 20000000000

.EXPORT_ALL_VARIABLES:

.PHONY: help run
help:
	@echo "make push-gdrive2hub GDRIVE_FILE_ID=your-file-id GDRIVE_IS_FOLDER=false"
	@echo "Optional: GDRIVE_FILE_NAME GDRIVE_OUTPUT_IMAGE GDRIVE_WORK_DIR PUSH=false CLEANUP_LOCAL_FILES=true"

run:
	@bash "$(ROOT_DIR)/container-services/copy-gdrive-files/scripts/run.sh"
