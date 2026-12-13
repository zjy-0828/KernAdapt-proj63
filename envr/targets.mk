# SPDX-License-Identifier: MIT
.DEFAULT_GOAL := help
export PYTHONDONTWRITEBYTECODE := 1
export LC_ALL := C.UTF-8
.PHONY: help check-env verify replay-mutex replay-rwsem replay-rwlock replay-mixed \
        demo-mutex demo-rwsem demo-rwlock demo-mixed demo-cooperation \
        docker-build build-kernel docker-demo build-rwlock test-all review-export

help:
	@echo 'Level 1 | make check-env verify | replay-mutex replay-rwsem replay-rwlock replay-mixed | test-all'
	@echo 'Level 2 | demo-mutex MUTEX_LAB=... | demo-rwsem | demo-rwlock READER_BUILD=...'
	@echo '          demo-mixed WORK=... | demo-cooperation | optional QEMU_LAB=...'
	@echo 'Level 3 | docker-build | build-kernel LINUX=... BUSYBOX=... WORK=NEW | docker-demo WORK=...'
	@echo '          build-rwlock LINUX=... READER_BUILD=NEW | review-export OUT=NEW'
check-env:
	@bash envr/scripts/check-env.sh
verify:
	@bash envr/scripts/verify.sh
replay-mutex:
	@bash tests/mutex/replay.sh
replay-rwsem: replay-proj63-rwsem
replay-rwlock: replay-proj63-thread-rwlock
	@python3 -B tests/rwlock/replay_legacy.py log/rwlock
	@python3 -B tests/rwlock/test_replay.py log/rwlock
replay-mixed: replay-proj63-mixed11
demo-mutex:
	@bash tests/mutex/live.sh
demo-rwsem: demo-proj63-rwsem
demo-rwlock:
	@bash envr/scripts/reader-live.sh
demo-mixed:
	@bash tests/mixed/live.sh
demo-cooperation:
	@bash tests/cooperation/live.sh
docker-build:
	@bash envr/scripts/docker-image.sh
build-kernel:
	@bash envr/scripts/build-mixed.sh
docker-demo:
	@bash envr/scripts/docker-boot.sh
build-rwlock:
	@bash tests/rwlock/build.sh "$$LINUX" "$$READER_BUILD"
test-all: verify replay-mutex replay-rwsem replay-rwlock replay-mixed test-proj63
review-export:
	@python3 -B envr/scripts/review_export.py "$$OUT"

.PHONY: replay-cooperation
replay-cooperation:
	@bash tests/cooperation/replay.sh
test-all: replay-cooperation
