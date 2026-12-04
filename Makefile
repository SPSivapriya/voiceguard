PYTHON ?= $(if $(OS),py -3.12,python3)

.PHONY: run evaluate-sample evaluate-phase6 operator-sample operator-metrics test lint benchmark benchmark-phase9 evaluate-development dataset load-data phase8 validate-submission

run:
	$(PYTHON) scripts/run_docker.py

evaluate-sample:
	uv run --locked --no-dev python -m voiceguard.cli.phase5 --input data/sample/phase5_calls.jsonl --output data/generated/phase5_sample_audit.json

evaluate-phase6:
	uv run --locked --no-dev python -m voiceguard.cli.phase6 --input data/sample/phase5_calls.jsonl --output data/generated/phase6_audit_report.json --database data/generated/voiceguard-phase6.sqlite3

operator-sample:
	uv run --locked --no-dev voiceguard batch-audit --input data/sample/phase5_calls.jsonl --output data/generated/phase10_operator_report.json --database data/generated/voiceguard-phase10.sqlite3

operator-metrics:
	uv run --locked --no-dev voiceguard metrics --database data/generated/voiceguard-phase10.sqlite3

test:
	uv run --locked --group dev pytest

lint:
	uv run --locked --group dev ruff check src tests benchmarks
	uv run --locked --group dev ruff format --check src tests benchmarks

validate-submission:
	$(PYTHON) scripts/validate_submission.py

benchmark:
	uv run --locked --no-dev python -m benchmarks.benchmark_runner
	uv run --locked --no-dev python -m benchmarks.result_processor

benchmark-phase9:
	uv run --locked --no-dev python -m benchmarks.benchmark_runner
	uv run --locked --no-dev python -m benchmarks.result_processor

evaluate-development:
	uv run --locked --no-dev python -m benchmarks.evaluate_development

phase8:
	uv run --locked --group dev python -c "from pathlib import Path; Path('data/generated/phase8').mkdir(parents=True, exist_ok=True)"
	uv run --locked --group dev coverage erase
	uv run --locked --group dev coverage run -m pytest --junitxml=data/generated/phase8/pytest-junit.xml
	uv run --locked --group dev coverage report
	uv run --locked --group dev coverage json -o data/generated/phase8/coverage.json
	uv run --locked --group dev coverage html -d data/generated/phase8/coverage-html
	uv run --locked --no-dev python -m benchmarks.evaluate_phase8
	uv run --locked --group dev python -m benchmarks.generate_phase8_reports
	uv run --locked --group dev coverage erase

dataset:
	uv run --locked --no-dev python scripts/generate_datasets.py

load-data:
	uv run --locked --no-dev python scripts/generate_load_data.py --count 100000
