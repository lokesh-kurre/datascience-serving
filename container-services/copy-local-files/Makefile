ROOT_DIR ?= $(abspath ../..)
-include $(ROOT_DIR)/.env

SOURCE_DIR ?=
OUTPUT_IMAGE ?=
DESTINATION_DIR ?= /data
DOCKERHUB_USERNAME ?= lokeshkurre
DOCKERHUB_TOKEN ?=
BUILD_DIR ?= $(ROOT_DIR)/build
WORK_DIR ?= $(BUILD_DIR)/local
TMPDIR ?= $(BUILD_DIR)/tmp
PYTHONPYCACHEPREFIX ?= $(TMPDIR)/pycache
PYTHON ?= python3
PUSH ?= true
CLEANUP_LOCAL_FILES ?= false
PARTITION_IMAGES ?= false
LAYERS_PER_IMAGE ?= 3
LAYER_BYTES ?= 20000000000

.EXPORT_ALL_VARIABLES:
.PHONY: help run
help:
	@echo "make push-local2hub SOURCE_DIR=/path/to/files OUTPUT_IMAGE=username/test:model-A"
	@echo "Optional: DESTINATION_DIR PARTITION_IMAGES=true LAYERS_PER_IMAGE=3 LAYER_BYTES=20000000000"
	@echo "PUSH=true publishes every image; PUSH=false loads images locally."
	@echo "CLEANUP_LOCAL_FILES=true deletes source files only after their image succeeds."

run:
	@bash "$(ROOT_DIR)/container-services/copy-local-files/scripts/run.sh"
