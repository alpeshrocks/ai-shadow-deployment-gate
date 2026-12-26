.PHONY: setup lint typecheck test check results demo serve

setup:  ## install Python dependencies
	uv sync

lint:  ## run ruff lint and format checks
	uv run ruff check .
	uv run ruff format --check .

typecheck:  ## run mypy strict checks
	uv run mypy

test:  ## run pytest suite (skips Ollama tests when unavailable)
	uv run pytest

check: lint typecheck test  ## run lint, typecheck, and tests

results:  ## rebuild results/RESULTS.md and results/scorecard.html from raw JSONL
	uv run python scripts/report.py
	uv run shadowgate scorecard --out results/scorecard.html

demo:  ## run offline end-to-end shadow gate demonstration
	uv run shadowgate demo

serve:  ## launch executive pilot scorecard server on 127.0.0.1:8813
	uv run shadowgate serve --host 127.0.0.1 --port 8813
