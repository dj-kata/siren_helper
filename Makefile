WINDOWS_UV ?= /mnt/c/Users/katao/.local/bin/uv.exe
WINDOWS_TRANSPORT ?= direct

ifeq ($(WINDOWS_TRANSPORT),bridge)
WINDOWS_TASK = UV_PROJECT_ENVIRONMENT=.venv-linux uv run --no-project --python 3.11 python scripts/windows-client.py
WINDOWS_BUILD = $(WINDOWS_TASK) build
WINDOWS_RUN = $(WINDOWS_TASK) run
WINDOWS_CHECK = $(WINDOWS_TASK) check
WINDOWS_SYNC = $(WINDOWS_TASK) sync
else ifeq ($(WINDOWS_TRANSPORT),direct)
# WSLからWindowsへ環境変数を渡し、Windows用venvを明示する。
WINDOWS_UV_COMMAND = env UV_PROJECT_ENVIRONMENT=.venv-win VIRTUAL_ENV= WSLENV="UV_PROJECT_ENVIRONMENT:VIRTUAL_ENV:$(WSLENV)" "$(WINDOWS_UV)"
WINDOWS_BUILD = $(WINDOWS_UV_COMMAND) run --locked python scripts/package_windows.py
WINDOWS_RUN = $(WINDOWS_UV_COMMAND) run python siren6_helper.pyw
WINDOWS_CHECK = $(WINDOWS_UV_COMMAND) --version
WINDOWS_SYNC = $(WINDOWS_UV_COMMAND) sync
else
$(error WINDOWS_TRANSPORT must be direct or bridge)
endif

SYNC_DEST ?= /mnt/d/bin/YouTubeLive

.PHONY: top all build-sync sync dist clean test build windows-check windows-sync siren6_helper.zip

top all dist siren6_helper.zip: build

build-sync sync: build
	@tmp=$$(mktemp -d); trap 'rm -rf "$$tmp"' EXIT; \
	unzip -q siren6_helper.zip -d "$$tmp" && rsync -av "$$tmp/siren6_helper" "$(SYNC_DEST)"

clean:
	@rm -f siren6_helper.zip siren6_helper.zip.sha256

build:
	@$(WINDOWS_BUILD)

windows-check:
	@$(WINDOWS_CHECK)

windows-sync:
	@$(WINDOWS_SYNC)

test:
	@$(WINDOWS_RUN)

DEVCONTAINER_IMAGE ?= localhost/siren6-helper-dev:dev
BASE_IMAGE ?= localhost/wslc-dev-base:dev
WSLC ?= /mnt/c/Program\ Files/WSL/wslc.exe
CONTAINER_ENGINE ?= $(WSLC)

.PHONY: build-devcontainer check-devcontainer

build-devcontainer:
	$(CONTAINER_ENGINE) build \
		--build-arg BASE_IMAGE=$(BASE_IMAGE) \
		-f .devcontainer/Containerfile \
		-t $(DEVCONTAINER_IMAGE) \
		.

check-devcontainer:
	$(CONTAINER_ENGINE) run --rm $(DEVCONTAINER_IMAGE) zsh --version
	$(CONTAINER_ENGINE) run --rm $(DEVCONTAINER_IMAGE) uv --version
