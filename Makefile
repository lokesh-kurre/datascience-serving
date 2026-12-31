ROOT_DIR ?= $(CURDIR)
-include $(ROOT_DIR)/.env

BUILD_DIR ?= $(ROOT_DIR)/build
TMPDIR ?= $(BUILD_DIR)/tmp
PYTHONPYCACHEPREFIX ?= $(TMPDIR)/pycache
PYTHON ?= python3
TRITON_ACTION ?= build-and-push

.EXPORT_ALL_VARIABLES:
.PHONY: help clean test pull-hf2local push-triton2hub
.PHONY: push-hf2hub push-external2hub push-gdrive2hub push-local2hub

help:
	@echo "Usage: make <target> [VARIABLE=value ...]"
	@echo "  push-external2hub        Mirror an external registry image to Docker Hub"
	@echo "  push-gdrive2hub          Package and push Google Drive files in /data"
	@echo "  push-hf2hub              Package and push Hugging Face models"
	@echo "  push-local2hub           Package and push offline files; optionally partition"
	@echo "  pull-hf2local            Download Hugging Face files only (HF_LOCAL_DIR)"
	@echo "  push-triton2hub          Update Triton, build and push minimal + wrapper images"
	@echo "                           TRITON_ACTION=info|compose|build|... selects a subcommand"
	@echo "  test                     Run container-service tests"
	@echo "  clean                    Remove build artifacts beneath the repository"
	@echo "All Makefiles include the root .env; command-line variables override defaults."

push-external2hub:
	@$(MAKE) --no-print-directory -C "$(ROOT_DIR)/container-services/copy-external-image" run

push-gdrive2hub:
	@$(MAKE) --no-print-directory -C "$(ROOT_DIR)/container-services/copy-gdrive-files" run

push-hf2hub:
	@$(MAKE) --no-print-directory -C "$(ROOT_DIR)/container-services/copy-hf-model" run

pull-hf2local:
	@$(MAKE) --no-print-directory -C "$(ROOT_DIR)/container-services/copy-hf-model" pull-local

push-local2hub:
	@$(MAKE) --no-print-directory -C "$(ROOT_DIR)/container-services/copy-local-files" run

push-triton2hub:
	@$(MAKE) --no-print-directory -C "$(ROOT_DIR)/container-services/build-slim-tritonserver" run

test:
	@mkdir -p "$(TMPDIR)"
	@$(PYTHON) -m unittest discover -s "$(ROOT_DIR)/scripts" -p 'test_*.py'

clean:
	@build_dir="$(abspath $(BUILD_DIR))"; \
	case "$$build_dir" in \
	  "$(ROOT_DIR)"/*) rm -rf -- "$$build_dir" ;; \
	  *) echo "Refusing to remove a build directory outside the repository." >&2; exit 1 ;; \
	esac
