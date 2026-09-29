.PHONY: check fix format lint typecheck test live help

# The single gate. CI and the pre-push hook both invoke exactly this target.
check: format lint typecheck test

format:
	uv run --frozen ruff format --check .

lint:
	uv run --frozen ruff check .

typecheck:
	uv run --frozen pyright

test:
	uv run --frozen pytest

# Not part of the gate: hits the real TypeSafe API and costs money.
live:
	uv run --frozen pytest -m live

fix:
	uv run --frozen ruff format .
	uv run --frozen ruff check --fix .

help:
	@echo "check  - the gate: format, lint, typecheck, test"
	@echo "fix    - apply formatting and autofixable lints"
	@echo "live   - run the live API contract test (costs money, needs TYPESAFE_API_KEY)"
