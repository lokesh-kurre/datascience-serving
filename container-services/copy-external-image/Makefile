ROOT_DIR ?= $(abspath ../..)
-include $(ROOT_DIR)/.env

EXTERNAL_SOURCE_IMAGE ?=
EXTERNAL_SOURCE_USERNAME ?=
SOURCE_ACCESS_TOKEN ?=
DOCKERHUB_USERNAME ?= lokeshkurre
DOCKERHUB_TOKEN ?=
EXTERNAL_OUTPUT_IMAGE ?=
BUILD_DIR ?= $(ROOT_DIR)/build
TMPDIR ?= $(BUILD_DIR)/tmp
PYTHONPYCACHEPREFIX ?= $(TMPDIR)/pycache

.EXPORT_ALL_VARIABLES:

.PHONY: help run
help:
	@echo "make push-external2hub EXTERNAL_SOURCE_IMAGE=ghcr.io/owner/image:latest"
	@echo "Optional: EXTERNAL_SOURCE_USERNAME SOURCE_ACCESS_TOKEN EXTERNAL_OUTPUT_IMAGE"

run:
	@bash "$(ROOT_DIR)/container-services/copy-external-image/scripts/run.sh"
