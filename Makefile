.PHONY: build test smoke demo

build:
	python3 scripts/build.py

test:
	./scripts/test.sh


smoke:
	PYTHONDONTWRITEBYTECODE=1 python3 src/agent/run_kernadapt_online.py --help


demo:
	./demo/run.sh --control-only


.PHONY: test-proj63
test-proj63: build
	python3 tests/proj63/test_bench.py
