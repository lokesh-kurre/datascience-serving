ROOT_DIR ?= $(CURDIR)
-include $(ROOT_DIR)/.env

BUILD_DIR ?= $(ROOT_DIR)/build
TMPDIR ?= $(BUILD_DIR)/tmp
PYTHONPYCACHEPREFIX ?= $(TMPDIR)/pycache
PYTHON ?= python3

.EXPORT_ALL_VARIABLES:
.PHONY: help info compose build push-minimal build-fastapi-wrapper push-fastapi-wrapper
.PHONY: copy-external-image copy-gdrive-files copy-hf-model build-slim-tritonserver clean test
.PHONY: hf2hub external2hub gdrive2hub triton2hub pull-hf2local
.PHONY: local2hub

help:
	@echo "Usage: make <target> [VARIABLE=value ...]"
	@echo "  external2hub             Mirror any external registry image to Docker Hub"
	@echo "  gdrive2hub               Package Google Drive files in /data"
	@echo "  hf2hub                   Package Hugging Face models in /hf_hub/<model-ID>"
	@echo "  pull-hf2local             Download Hugging Face files only (HF_LOCAL_DIR)"
	@echo "  local2hub                Package offline files; optionally partition images"
	@echo "  triton2hub               Update Triton, build and push minimal + wrapper images"
	@echo "  info compose build push-minimal build-fastapi-wrapper push-fastapi-wrapper"
	@echo "                           Existing standalone Triton build operations"
	@echo "  test                     Run container-service tests"
	@echo "  clean                    Remove build artifacts beneath the repository"
	@echo "All Makefiles include the root .env; command-line variables override defaults."

info compose build push-minimal build-fastapi-wrapper push-fastapi-wrapper:
	@$(MAKE) --no-print-directory -C "$(ROOT_DIR)/container-services/build-slim-tritonserver" "$@"

external2hub copy-external-image:
	@$(MAKE) --no-print-directory -C "$(ROOT_DIR)/container-services/copy-external-image" run

gdrive2hub copy-gdrive-files:
	@$(MAKE) --no-print-directory -C "$(ROOT_DIR)/container-services/copy-gdrive-files" run

hf2hub copy-hf-model:
	@$(MAKE) --no-print-directory -C "$(ROOT_DIR)/container-services/copy-hf-model" run

pull-hf2local:
	@$(MAKE) --no-print-directory -C "$(ROOT_DIR)/container-services/copy-hf-model" pull-local

local2hub:
	@$(MAKE) --no-print-directory -C "$(ROOT_DIR)/container-services/copy-local-files" run

triton2hub build-slim-tritonserver:
	@$(MAKE) --no-print-directory -C "$(ROOT_DIR)/container-services/build-slim-tritonserver" build-and-push

test:
	@mkdir -p "$(TMPDIR)"
	@$(PYTHON) -m unittest discover -s "$(ROOT_DIR)/scripts" -p 'test_*.py'

clean:
	@build_dir="$(abspath $(BUILD_DIR))"; \
	case "$$build_dir" in \
	  "$(ROOT_DIR)"/*) rm -rf -- "$$build_dir" ;; \
	  *) echo "Refusing to remove a build directory outside the repository." >&2; exit 1 ;; \
	esac
