# SPDX-License-Identifier: MIT
.DEFAULT_GOAL := help
export PYTHONDONTWRITEBYTECODE := 1
export LC_ALL := C.UTF-8
.PHONY: help check-env verify replay-mutex replay-rwsem replay-rwlock replay-mixed \
        demo-mutex demo-rwsem demo-rwlock demo-mixed demo-cooperation \
        docker-build build-kernel docker-demo build-rwlock test-all review-export

help:
	@echo 'Competition snapshot | make review, make verify-results, make demo'
	@echo 'Restore the full project before full archive and history targets (docs/精简版复核.md).'
	@echo 'Offline review | verify-proj63 (PI, native latency and 8 LockCoop studies; excludes holdout)'
	@echo 'By scope | verify-proj63-locks, verify-proj63-coop, test-proj63-judge'
	@echo 'Offline with Git history | verify-coop-quick (qualification and pilots), verify-coop (full replay including split holdout)'
	@echo 'Offline without Git | verify-coop-data (current archive including split holdout, no historical replay)'
	@echo '6-vCPU KVM | check-coop (no boot), smoke-coop, retest-coop (all new measurements)'
	@echo 'Dec 16 | replay-kvm-1216 verify-kvm-1216 (offline) | check-kvm-inputs-1216 preflight-chain-1216 (no boot)'
	@echo 'Optional TCG archive | verify-cloud-1215 DOT_REFERENCE=/path/to/pinned/review/repo'
	@echo 'P0 offline | replay-p0 replay-p0-history replay-rwsem-abba test-p0 verify-dot'
	@echo 'P0 Linux | check-p0 build-p0 preflight-p0 demo-p0 replay-p0-local | see README'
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
	@python3 -B tests/rwlock/replay_legacy.py evidence/log/rwlock
	@python3 -B tests/rwlock/test_replay.py evidence/log/rwlock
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

# P0 is an additional candidate. Nothing in the offline chain starts a guest.
PYTHON ?= python3
DOT_REFERENCE ?= .
P0_TEST := tests/proj63/integration
P0_KIT := kernel/patches/p0-1215
P0_PY = $(PYTHON) -X utf8 -IB

.PHONY: replay-p0 replay-p0-history replay-rwsem-abba test-p0 verify-dot
replay-p0:
	@$(P0_PY) $(P0_TEST)/demo.py replay-cold
replay-p0-history:
	@$(P0_PY) $(P0_TEST)/demo.py replay-history
replay-rwsem-abba:
	@$(P0_PY) $(P0_TEST)/demo.py replay-rwsem-abba
test-p0:
	@$(P0_PY) $(P0_TEST)/source.py
	@$(P0_PY) $(P0_TEST)/negative.py
	@$(P0_PY) $(P0_TEST)/models/check.py
	@$(P0_PY) $(P0_TEST)/diagnostics.py
verify-dot: replay-p0-history replay-rwsem-abba test-p0
	@$(P0_PY) $(P0_TEST)/facts.py --reference "$(DOT_REFERENCE)"

# Require explicit inputs for the optional Linux x86_64 operations.
.PHONY: check-p0 build-p0 preflight-p0 demo-p0 replay-p0-local
check-p0:
	$(if $(strip $(LINUX)),,$(error pass LINUX=/path/to/linux-6.18.tar.xz))
	@$(P0_PY) $(P0_TEST)/source.py --linux "$$LINUX"
build-p0:
	$(if $(strip $(LINUX)),,$(error pass LINUX=/path/to/linux-6.18.tar.xz))
	$(if $(strip $(P0_BUILD)),,$(error pass P0_BUILD=/new/build/path))
	@$(P0_PY) $(P0_TEST)/source.py
	@$(P0_PY) $(P0_KIT)/rebuild.py build . "$$LINUX" "$$P0_BUILD"
preflight-p0: override P0_ACTION := preflight-p0
demo-p0: override P0_ACTION := live-p0
replay-p0-local: override P0_ACTION := replay-p0
preflight-p0 demo-p0 replay-p0-local:
	$(if $(strip $(P0_BUILD)),,$(error pass P0_BUILD=/path/to/build))
	$(if $(strip $(P0_OUT)),,$(error pass P0_OUT=/path/to/guest/results))
	$(if $(strip $(IMAGE_SHA)),,$(error pass IMAGE_SHA=verified_bzImage_sha256))
	@$(P0_PY) $(P0_TEST)/demo.py $(P0_ACTION) "$$P0_BUILD" "$$P0_OUT" "$$IMAGE_SHA"

# These targets only replay retained data or validate synthetic examples.
.PHONY: replay-kvm-1216 verify-kvm-1216 preflight-chain-1216
replay-kvm-1216:
	@$(P0_PY) $(P0_TEST)/replay_kvm.py
verify-kvm-1216: replay-kvm-1216
	@$(P0_PY) $(P0_TEST)/test_replay_kvm.py
	@cd $(P0_TEST)/fairness && $(PYTHON) -B -S -m unittest test_offline_progress test_paired_fairness
	@cd $(P0_TEST)/rwsem-cancel-contract && sha256sum -c SHA256SUMS && $(PYTHON) -B -S test_verify_lifecycle.py

preflight-chain-1216:
	@$(P0_PY) $(P0_TEST)/live-chain-release.py --preflight $${CHAIN_LAB:+--lab="$$CHAIN_LAB"} $${QEMU_ROOT:+--qemu-root="$$QEMU_ROOT"}

# Research inputs live outside the default checkout. No patch touches LINUX_TREE.
.PHONY: check-kvm-inputs-1216
check-kvm-inputs-1216:
	$(if $(strip $(LINUX_TREE)),,$(error pass LINUX_TREE=/path/to/linux-6.18))
	$(if $(strip $(RESEARCH_INPUTS)),,$(error pass RESEARCH_INPUTS=/path/to/fixture-inputs.zip))
	@$(P0_PY) $(P0_TEST)/prepare_kvm.py --tree "$$LINUX_TREE" --research "$$RESEARCH_INPUTS"

# The three TCG batches stay on the review ref, not in the default tree.
.PHONY: replay-cloud-1215
replay-cloud-1215:
	@$(P0_PY) $(P0_TEST)/replay_cloud.py --reference "$(DOT_REFERENCE)"

.PHONY: verify-cloud-1215
verify-cloud-1215: replay-cloud-1215
	@$(P0_PY) $(P0_TEST)/test_replay_cloud.py "$(DOT_REFERENCE)"

# Offline data checks are independent of the live build, holdout and release gates.
JUDGE_DIR := tests/proj63/judge
.PHONY: verify-proj63 verify-proj63-locks verify-proj63-coop test-proj63-judge
verify-proj63: verify-proj63-locks verify-proj63-coop
	@echo 'Verified archived lock and cooperation results only. No new guest runs or holdout verdict.'
verify-proj63-locks:
	@$(PYTHON) -B -S -X utf8 $(JUDGE_DIR)/pi.py
	@$(PYTHON) -B -S -X utf8 $(JUDGE_DIR)/latency.py
verify-proj63-coop:
	@$(PYTHON) -B -S -X utf8 $(JUDGE_DIR)/coop.py
test-proj63-judge:
	@$(PYTHON) -B -S -X utf8 $(COOP_TEST)/test_stats.py
	@$(PYTHON) -B -S -X utf8 -m unittest discover -s $(JUDGE_DIR)

# Keep the archived studies and live guest commands separate.
COOP_TEST := tests/proj63/kernadapt-cooperation
.PHONY: verify-coop-quick verify-coop-data verify-coop check-coop smoke-coop retest-coop
verify-coop-quick:
	@bash $(COOP_TEST)/offline.sh quick
verify-coop-data:
	@bash $(COOP_TEST)/offline.sh data
verify-coop:
	@bash $(COOP_TEST)/offline.sh all
check-coop:
	@bash $(COOP_TEST)/run.sh check
smoke-coop:
	@bash $(COOP_TEST)/run.sh smoke
retest-coop:
	@bash $(COOP_TEST)/run.sh full

# Replay only the single-host control experiment. No KVM required.
.PHONY: verify-control-continuous
verify-control-continuous:
	@$(PYTHON) -B -S -X utf8 $(COOP_TEST)/continuous/verify.py
