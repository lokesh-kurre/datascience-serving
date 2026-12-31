ROOT_DIR ?= $(abspath ../..)
-include $(ROOT_DIR)/.env

LOCAL_SOURCE_DIR ?=
LOCAL_OUTPUT_IMAGE ?=
LOCAL_DESTINATION_DIR ?= /data
DOCKERHUB_USERNAME ?= lokeshkurre
DOCKERHUB_TOKEN ?=
BUILD_DIR ?= $(ROOT_DIR)/build
LOCAL_WORK_DIR ?= $(BUILD_DIR)/local
TMPDIR ?= $(BUILD_DIR)/tmp
PYTHONPYCACHEPREFIX ?= $(TMPDIR)/pycache
PYTHON ?= python3
PUSH ?= true
CLEANUP_LOCAL_FILES ?= false
PARTITION_IMAGES ?= false
LAYERS_PER_IMAGE ?= 3
LAYER_BYTES ?= 20000000000

.EXPORT_ALL_VARIABLES:
.PHONY: help run build-local-image
help:
	@echo "make push-local2hub LOCAL_SOURCE_DIR=/path/to/files LOCAL_OUTPUT_IMAGE=username/test:model-A"
	@echo "Build only: make build-local-image (same parameters; no publishing)"
	@echo "Optional: LOCAL_DESTINATION_DIR PARTITION_IMAGES=true LAYERS_PER_IMAGE=3 LAYER_BYTES=20000000000"
	@echo "PUSH=true publishes every image; PUSH=false loads images locally."
	@echo "CLEANUP_LOCAL_FILES=true deletes source files only after their image succeeds."

run:
	@bash "$(ROOT_DIR)/container-services/copy-local-files/scripts/run.sh"

build-local-image:
	@PUSH=false bash "$(ROOT_DIR)/container-services/copy-local-files/scripts/run.sh"
