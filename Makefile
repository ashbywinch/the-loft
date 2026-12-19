# Makefile for The Loft — family history museum web app.
# Single dev entry point: every dev action goes through make.
# CI runs exactly: make setup && make lint-github && make coverage && make
# verify — then make lucidlint (the code-health gate, from its own repo) — the
# suites run ONCE (inside coverage), never twice (2026-08-11: make test + make
# coverage both re-ran pytest and vitest in CI). make test stays as the local
# fast gate.

# The shell pin — make's default /bin/sh is dash on Debian/Ubuntu and the
# CI runners; dash has no pipefail. Pin bash once, never `set -o pipefail`
# inside recipes (the scaffold standard: a bash-ism recipe passes on macOS
# and dies in CI).
SHELL := /bin/bash
.SHELLFLAGS := -eu -o pipefail -c

.PHONY: help setup install app-build install-wrangler build-worker-artifact serve lint lint-github typecheck typecheck-update-baseline test coverage format clean eval evals eval-changed verify no-pii scan-docs scan-photos adopt ingest confirm

PYTHON := .venv/bin/python
RUFF := .venv/bin/ruff
PYREFLY := .venv/bin/pyrefly
NPM := npm

GREEN := \033[0;32m
YELLOW := \033[0;33m
RED := \033[0;31m
NC := \033[0m

help:
	@echo "The Loft — available commands:"
	@echo "  ${GREEN}make setup${NC}        Create venv, install deps (Python + JS) + pre-commit hooks"
	@echo "  ${GREEN}make serve${NC}        Serve app/ on the LAN — open the printed address on any device"
	@echo "  ${GREEN}make install${NC}      Install the nightly export/backup timer (user systemd)"
	@echo "  ${GREEN}make lint${NC}         Check code quality (ruff + eslint)"
	@echo "  ${GREEN}make typecheck${NC}    Static type check (pyrefly + Worker tsc)"
	@echo "  ${GREEN}make test${NC}         Run tests (lint + typecheck gate; pytest + vitest)"
	@echo "  ${GREEN}make format${NC}       Auto-fix formatting issues"
	@echo "  ${GREEN}make coverage${NC}     Run tests with coverage report"
	@echo "  ${GREEN}make evals${NC}        Run the real-model evals (pytest -m eval + Worker vitest evals; the gateway config comes from .env + CLOUDFLARE_AIGATEWAY_TOKEN via scripts/model-env.sh)"
	@echo "  ${GREEN}make verify${NC}       Run the archive-quality data checks (pytest -m archive — the drift guard, completeness, no-PII)"
	@echo "  ${GREEN}make eval-changed${NC} Run only the evals the current changes affect"
	@echo "  ${GREEN}make eval${NC}         One Python eval flow: make eval ARGS=\"-k ...\" (see pyproject's eval markers)"
	@echo "  ${GREEN}make scan-docs${NC}    Scan documents from the FF-680W into ~/loft/inbox (ARGS=\"--job …\")"
	@echo "  ${GREEN}make scan-photos${NC}  Scan photos from the FF-680W into ~/loft/inbox (ARGS=\"--job …\")"
	@echo "  ${GREEN}make adopt${NC}        Register a user scan folder in the registry in place (ARGS=\"<folder> --label …\")"
	@echo "  ${GREEN}make ingest${NC}       Classify + orient + read a batch (ARGS=\"<batch-id>\")"
	@echo "  ${GREEN}make confirm${NC}      User confirmation gate for a batch's guessed text (ARGS=\"<batch-id>\")"
	@echo "  ${GREEN}make clean${NC}        Remove .venv, node_modules and generated files"

setup:
	@uv --version >/dev/null 2>&1 || curl -LsSf https://astral.sh/uv/install.sh | sh
	@uv sync --locked
	@if [ ! -d node_modules ] || [ ! -f node_modules/.package-lock.json ] || [ package-lock.json -nt node_modules/.package-lock.json ]; then $(NPM) ci --no-audit --no-fund; fi  # ci stays reproducible; skipped when the lock is unchanged (2026-08-13: a full reinstall on every make call was the suite's fixed 3 s tax)
	@uv run pre-commit install
	@[ -n "$${CI:-}" ] || { [ -f .env ] || cp .env.example .env; }  # CI carries its own gateway env (ci.yml); the copy is for local shells only — .env.example's blank values would wipe it
	@$(MAKE) --no-print-directory app-build  # CI builds it too, so a broken bundle fails the gate

app-build:
	@$(NPM) run build

# The deploy artifacts' one tool: pinned Wrangler, provisioned into the project
# beside .venv by a make target (never an install step in ci.yml).
WRANGLER_VERSION ?= 4.173.1
WRANGLER_TOOLS := .tools/wrangler
WRANGLER := $(abspath $(WRANGLER_TOOLS)/node_modules/.bin/wrangler)

install-wrangler:
	@if [ -x "$(WRANGLER)" ] && [ "$$(cat $(WRANGLER_TOOLS)/.version 2>/dev/null)" = "$(WRANGLER_VERSION)" ]; then \
		echo "== wrangler v$(WRANGLER_VERSION) (installed, pin-matched) =="; \
	else \
		echo "== wrangler: provisioning pinned v$(WRANGLER_VERSION) into $(WRANGLER_TOOLS) =="; \
		rm -rf "$(WRANGLER_TOOLS)"; \
		mkdir -p "$(WRANGLER_TOOLS)"; \
		$(NPM) install --prefix "$(WRANGLER_TOOLS)" --no-save --no-audit --no-fund "wrangler@$(WRANGLER_VERSION)"; \
		echo "$(WRANGLER_VERSION)" > "$(WRANGLER_TOOLS)/.version"; \
	fi

build-worker-artifact: install-wrangler
	@WRANGLER="$(WRANGLER)" scripts/build-worker-artifact.sh worker-bundle

serve: setup
	@set -a; [ -f .env ] && . ./.env; set +a; ./scripts/loft serve --host 0.0.0.0 --port 8000 --reload

# Install the nightly export/backup timer for this checkout (a user systemd
# unit; `Persistent=true` catches up a missed run on the next boot/login).
install: setup
	@./scripts/install-nightly.sh


# ruff's scope: every Python package in the tree. The pre-commit hooks check
# these dirs; a narrower local target lets a file here fail the hook while
# `make lint` said it was fine (measured: loft/ and loft/pipeline/ were never linted
# locally, so the first commit touching them was refused by the hook).
PY_DIRS := loft/ tests/ scripts/

lint: setup
	@$(RUFF) check $(PY_DIRS)
	@$(PYTHON) -m compileall -q $(PY_DIRS)  # a parse error survives ruff/pyrefly — compile it
	@$(PYTHON) -c "from pathlib import Path; css = Path('app/styles.css').read_text(); a, b = css.count('{'), css.count('}'); assert a == b, f'app/styles.css has {a} open and {b} close braces — an unclosed block swallows everything after it (2026-08-16: a mangled .rv-txa block hid the portrait media query and most review styles)'"
	@$(NPM) run lint

lint-github: setup
	@$(RUFF) check $(PY_DIRS) --output-format=github
	@$(NPM) run lint

typecheck: setup
	@$(PYTHON) scripts/pyrefly-lock.py check --pyrefly-config pyrefly.toml
	@$(NPM) run typecheck

# After a deliberate diagnostic change, commit the refresh (the lock fails
# on STALE baseline entries — an error the code no longer produces).
typecheck-update-baseline: setup
	@$(PYTHON) scripts/pyrefly-lock.py update-baseline --pyrefly-config pyrefly.toml

test: setup lint typecheck
	@$(PYTHON) -m pytest
	@$(NPM) run test

coverage: setup lint typecheck
	@$(PYTHON) -m pytest --cov=loft --cov-report=term-missing --cov-report=xml
	@$(NPM) run coverage

# Anything that hits the model goes through scripts/model-env.sh: it loads the
# project's gateway config from .env and refuses a base URL that is not the
# Cloudflare gateway, so no run can silently use a local proxy (and PYTHONPATH
# is set once, for every child). See the script's header.
evals: setup
	@scripts/model-env.sh $(PYTHON) -m pytest -m eval -q $(ARGS)
	@scripts/model-env.sh $(NPM) run test:evals

# lucidlint (github.com/ashbywinch/lucidlint) — the deterministic code-health
# gate, wired from its own repo per the project decision (2026-08-16, user):
# the in-repo code-health tools were deleted in its favour. The gate
# provisions its own environment — this target downloads the self-contained
# release bundle (SHA256SUMS-verified) into lucidlint-dist/ (gitignored), so
# CI == developer on the same compiled binary.
#
# The pin is authoritative. Current: 0.10.0 (2026-11-29) — its four new fail
# families (undeclared-attribute, latent-class, large-function,
# stale-suppression) were cleared in code, and record-shape's global ignore
# was removed: 52 findings fixed in code, the residual wire/data shapes judged
# per site (docs/PLAN/lucidlint-review-log.md §1.5, §2.2). History: 0.7.1
# from 2026-11-11 (global-state and duplicate-module, §1.6/§1.7), 0.5.0 from
# 2026-09-16, 0.1.0 from 2026-08-29. install-lucidlint verifies the
# installed bundle's version marker against LUCIDLINT_VERSION and re-downloads
# only on a mismatch or a missing marker. A bare file-existence guard let a
# stale bundle from an earlier release sit in the gitignored dist (never
# refreshed on pull), so the local gate ran an old binary while CI's fresh
# checkout ran the pinned version and failed 28 findings the old binary never
# saw. The marker is written only by the verified download; a bundle whose
# marker matches the pin IS the pinned version.
.PHONY: install-lucidlint lucidlint
LUCIDLINT_VERSION ?= 0.10.0
LUCIDLINT_ARCH ?= x86_64-unknown-linux-musl
LUCIDLINT_DIST := lucidlint-dist
LUCIDLINT_BUNDLE := $(LUCIDLINT_DIST)/lucidlint.py
LUCIDLINT_VERSION_FILE := $(LUCIDLINT_DIST)/.version

install-lucidlint:
	@if [ -f $(LUCIDLINT_BUNDLE) ] && [ "$$(cat $(LUCIDLINT_VERSION_FILE) 2>/dev/null)" = "$(LUCIDLINT_VERSION)" ]; then \
		echo "== lucidlint v$(LUCIDLINT_VERSION) (installed, pin-matched) =="; \
	else \
		echo "== lucidlint: installed bundle is not v$(LUCIDLINT_VERSION) — re-downloading the pinned release =="; \
		rm -rf $(LUCIDLINT_DIST); \
		$(MAKE) --no-print-directory $(LUCIDLINT_BUNDLE); \
	fi

$(LUCIDLINT_BUNDLE):
	@mkdir -p $(LUCIDLINT_DIST)
	@curl -fsSLo $(LUCIDLINT_DIST)/lucidlint-v$(LUCIDLINT_VERSION)-$(LUCIDLINT_ARCH).tar.gz https://github.com/ashbywinch/lucidlint/releases/download/v$(LUCIDLINT_VERSION)/lucidlint-v$(LUCIDLINT_VERSION)-$(LUCIDLINT_ARCH).tar.gz
	@curl -fsSLo $(LUCIDLINT_DIST)/SHA256SUMS https://github.com/ashbywinch/lucidlint/releases/download/v$(LUCIDLINT_VERSION)/SHA256SUMS
	@cd $(LUCIDLINT_DIST) && grep "lucidlint-v$(LUCIDLINT_VERSION)-$(LUCIDLINT_ARCH).tar.gz" SHA256SUMS | sha256sum --check --status
	@tar -xzf $(LUCIDLINT_DIST)/lucidlint-v$(LUCIDLINT_VERSION)-$(LUCIDLINT_ARCH).tar.gz -C $(LUCIDLINT_DIST) --strip-components=1
	@rm -f $(LUCIDLINT_DIST)/lucidlint-v$(LUCIDLINT_VERSION)-$(LUCIDLINT_ARCH).tar.gz $(LUCIDLINT_DIST)/SHA256SUMS
	@echo "$(LUCIDLINT_VERSION)" > $(LUCIDLINT_VERSION_FILE)

lucidlint: install-lucidlint
	@echo "== lucidlint gate =="
	# The baseline acknowledges the current debt (2026-09-19, user: baseline
	# it until the migration PR merges; the debt is then fixed, not ignored).
	# The tool scans its own baseline file and reports a noop on it — the
	# filter drops that one self-finding (upstream: lucidlint must not scan
	# its own data); everything else fails the gate.
	@$(PYTHON) $(LUCIDLINT_BUNDLE) --repo . --baseline lucidlint.json --json > $(LUCIDLINT_DIST)/.last.json 2> $(LUCIDLINT_DIST)/.last.err; \
		status=$$?; \
		if [ $$status -gt 1 ]; then \
			echo "lucidlint: the scanner failed (exit $$status) — the gate cannot decide:"; \
			cat $(LUCIDLINT_DIST)/.last.err; \
			exit 1; \
		fi; \
		$(PYTHON) -c 'import json, sys; d = json.load(open(sys.argv[1])); bad = [a for a in d["actions"] if a["severity"] == "fail" and a["file"] != "lucidlint.json"]; print(f"== lucidlint: {len(bad)} new action(s)"); sys.exit(1 if bad else 0)' $(LUCIDLINT_DIST)/.last.json
	# the tool exits 1 when findings exist; 0 when it found none. Anything
	# higher is the scanner failing (a crash, a bad flag) and must fail the
	# gate loudly — a crash that emits an empty action list would otherwise
	# read as "no findings".

eval: evals

verify: setup
	@$(PYTHON) -m pytest -m archive -q || [ $$? -eq 5 ]  # exit 5 = nothing selected (pre-B, the markers land later); real failures still fail

# The no-PII guard alone — the pre-push hook and the CI step run this. The
# marker source is the local archive, or the PII_MARKERS secret in CI (the
# checkout has no archive). It scans text files only; seconds, not minutes.
no-pii: setup
	@$(PYTHON) -m pytest -m archive tests/test_no_pii_in_repo.py -q

eval-changed: setup
	@MARKERS=$$($(PYTHON) -m loft.evals.affected_evals); \
	WORKER_CHANGED=$$( { git diff --name-only; git diff --cached --name-only; git diff --name-only origin/main 2>/dev/null || true; } | grep -E '^(worker/src/(review|identify)/|worker/src/(review_api|prompt_text|model_client|json_object)\.ts|worker/evals/)' | sort -u || true); \
	if [ -n "$$WORKER_CHANGED" ]; then \
		echo "running the Worker review/identify evals"; \
		scripts/model-env.sh $(NPM) run test:evals; \
	fi; \
	if [ "$$MARKERS" = "none" ]; then \
		if [ -z "$$WORKER_CHANGED" ]; then echo "no evals affected by the current changes"; fi; \
	else \
		echo "running the affected evals ($$MARKERS)"; \
		scripts/model-env.sh $(PYTHON) -m pytest -m "(eval or archive) and ($$MARKERS)" -q; \
	fi

format: setup
	@$(RUFF) check --fix $(PY_DIRS)
	@$(RUFF) format $(PY_DIRS)
	@$(NPM) run format

scan-docs: setup
	@$(PYTHON) -m loft.cli.scan docs $(ARGS)

scan-photos: setup
	@$(PYTHON) -m loft.cli.scan photos $(ARGS)

adopt: setup
	@$(PYTHON) -m loft.pipeline.adopt $(ARGS)

ingest: setup
	@$(PYTHON) -m loft.pipeline.chain process $(ARGS)

confirm: setup
	@$(PYTHON) -m loft.pipeline.chain review $(ARGS)

pipeline: setup
	@$(PYTHON) -m loft.pipeline.chain $(ARGS)
clean:
	@rm -rf .venv node_modules htmlcov/ app/coverage/
	@rm -f .coverage coverage.xml
	@find . -type d -name "__pycache__" -exec rm -rf {} + 2>/dev/null || true
	@find . -type f -name "*.pyc" -delete
