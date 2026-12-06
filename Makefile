.PHONY: check lint lint-py lint-js typecheck test test-py test-js format

PYTHON ?= python3
PYTEST ?= pytest
NODE ?= node

check: lint typecheck test

lint: lint-py lint-js

lint-py:
	@if command -v ruff >/dev/null 2>&1; then \
		ruff check zrb_avatar tests zrb_init.py; \
	else \
		flake8 --select=F zrb_avatar tests zrb_init.py; \
	fi

lint-js:
	@for f in zrb_avatar/js/*.js app/*.js tools/*.mjs; do \
		$(NODE) --check "$$f" || exit 1; \
	done
	@echo "JS/MJS syntax ok"

typecheck:
	pyright

format:
	@if command -v ruff >/dev/null 2>&1; then \
		ruff format zrb_avatar tests zrb_init.py; \
		ruff check --fix zrb_avatar tests zrb_init.py; \
	else \
		black zrb_avatar tests zrb_init.py && isort zrb_avatar tests zrb_init.py; \
	fi

test: test-py test-js

test-py:
	$(PYTEST)

test-js:
	$(NODE) --test tests/js/test_frontend.mjs
