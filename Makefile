.PHONY: build test test-all audit smoke demo verify-results

build:
	python3 scripts/build.py

test:
	./scripts/test.sh

audit:
	./scripts/audit-public.sh

smoke:
	PYTHONDONTWRITEBYTECODE=1 python3 src/agent/run_kernadapt_online.py --help

test-all:
	./tests/run.sh

demo:
	./scripts/demo/run.sh

.PHONY: review
review:
	python3 -IB scripts/check_compact.py

verify-results:
	python3 tests/verify_results.py

.PHONY: test-proj63
test-proj63: build
	python3 tests/proj63/test_bench.py


.PHONY: demo-proj63-db replay-proj63-db show-proj63-db
demo-proj63-db:
	./tests/proj63/route-db/demo.sh live

replay-proj63-db:
	./tests/proj63/route-db/demo.sh verify

show-proj63-db:
	./tests/proj63/route-db/demo.sh show

.PHONY: demo-proj63-rwsem replay-proj63-rwsem show-proj63-rwsem
demo-proj63-rwsem:
	./tests/proj63/route-stage3/demo.sh live

replay-proj63-rwsem:
	./tests/proj63/route-stage3/demo.sh verify

show-proj63-rwsem:
	./tests/proj63/route-stage3/demo.sh show

.PHONY: demo-proj63-thread-rwlock replay-proj63-thread-rwlock show-proj63-thread-rwlock
demo-proj63-thread-rwlock:
	./tests/proj63/route-stage4/demo.sh live

replay-proj63-thread-rwlock:
	./tests/proj63/route-stage4/demo.sh verify

show-proj63-thread-rwlock:
	./tests/proj63/route-stage4/demo.sh show

.PHONY: replay-proj63-candidate-sql
replay-proj63-candidate-sql:
	./tests/proj63/candidate-sql/replay.sh

.PHONY: replay-proj63-mixed11
replay-proj63-mixed11:
	bash tests/proj63/mixed-vm/replay-mixed11.sh

include envr/targets.mk
