.PHONY: up test backfill powerbi

FROM ?= 2016-11-01
TO ?= 2017-02-28

up: ## Start everything
	docker compose up -d --wait

test: ## Tests, lint and types, without Docker. CI runs the same
	uv run ruff check .
	uv run ruff format --check .
	uv run basedpyright --warnings
	uv run pytest -q
	uv run --directory agent ruff check .
	uv run --directory agent ruff format --check .
	uv run --directory agent basedpyright --warnings
	uv run --directory agent pytest -q

backfill: ## Load bronze day by day, then build silver and gold once
	scripts/backfill.sh $(FROM) $(TO)

powerbi: ## Build the Power BI model from the Ossie file
	uv run python semantic/build_powerbi.py
