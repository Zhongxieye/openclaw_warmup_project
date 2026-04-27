PYTHON ?= python3
SAMPLE ?= inputs/openclaw_research_workflow_sample.json
RUN_DIR ?= runs/dev

.PHONY: install test compile run eval bootstrap

install:
	$(PYTHON) -m pip install -e .[dev]

test:
	pytest -q

compile:
	ocwarmup compile --sample $(SAMPLE) --out $(RUN_DIR)/compiled

run:
	ocwarmup run --sample $(SAMPLE) --run-dir $(RUN_DIR) --mode offline

eval:
	ocwarmup eval --sample $(SAMPLE) --run-dir $(RUN_DIR)

bootstrap:
	bash scripts/bootstrap_agents_workspace.sh
