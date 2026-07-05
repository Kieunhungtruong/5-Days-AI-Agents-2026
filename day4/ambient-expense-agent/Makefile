.PHONY: install playground run generate-traces grade

install:
	uv sync

playground:
	agents-cli playground

run:
	uv run uvicorn expense_agent.fast_api_app:app --host 0.0.0.0 --port 8080

generate-traces:
	uv run python tests/eval/generate_traces.py

grade:
	GOOGLE_CLOUD_PROJECT=local-eval-placeholder GOOGLE_CLOUD_LOCATION=global uv run agents-cli eval grade --config tests/eval/eval_config.yaml
