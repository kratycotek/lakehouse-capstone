.PHONY: up test test-lake evals backfill powerbi check-powerbi dbt-docs evidence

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

test-lake: ## The real pipeline on a small DuckLake: every dbt model and test. About seven minutes
	uv run pytest -q -m lake

evals: ## Ask the real agent 38 questions and write agent/evals/report.md. Needs Docker and a Claude login, about $$1
	set -a && . ./.env && set +a && uv run --directory agent python -m evals.run

evidence: ## Show pruning, time travel and a schema change on the real tables
	docker compose exec -T airflow-scheduler python - < scripts/evidence.py > docs/evidence-lakehouse.md

dbt-docs: ## Every table and column as a website, at http://localhost:8088
	docker compose exec airflow-scheduler dbt docs generate --target-path /tmp/dbt-docs
	docker compose cp airflow-scheduler:/tmp/dbt-docs ./dbt/target
	uv run python -m http.server 8088 --directory dbt/target

backfill: ## Load the period of .env day by day, then build silver and gold once. Or only a part: FROM=... TO=...
	scripts/backfill.sh $(FROM) $(TO)

check-powerbi: ## Compare every metric in Power BI with its SQL. Open and refresh the project in Power BI Desktop first
	set -a && . ./.env && set +a && uv run python scripts/check_powerbi.py

powerbi: ## Build the Power BI model from the Ossie file
	uv run python semantic/build_powerbi.py
