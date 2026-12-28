# SPDX-License-Identifier: Apache-2.0
PYTHON ?= python3
REPORT_DIR ?= $(CURDIR)/artifacts/multinode
PACKAGE ?= $(CURDIR)/dist/aclt-singlehost-update.zip
CI_WORKER ?= $(CURDIR)/experiments/aclt-minimal-verifier-state3/build/worker-ci
.DEFAULT_GOAL := help
.PHONY: help check check-docs test test-python test-singlehost test-multinode test-authority build-worker build-worker-ci workflow status manifests check-manifests package

help:
	@printf '%s\n' 'make check-study     Replay study logs (STUDY_ARGS="--help" lists optional datasets)'
	@printf '%s\n' 'make check           Python regression tests and metadata checks' 'make test            All local tests (includes compilers and sanitizers)' 'make test-multinode  Local admission/message ordering checks; no VMs' 'make test-claim-codec Python/Rust CBOR cross-check; SHA fields recorded' 'make test-minimal-verifier Experimental Ask/Solve/Verify loop' 'make test-minimal-verifier-multivm Local QEMU guests; MULTIVM_GUESTS=... MULTIVM_KERNEL=... MULTIVM_OUTPUT=/new/path' 'make test-rir-independent Raw-artifact Rust entry and exact outcome bytes; RIR_INDEPENDENT_REPORT=/new/report.json' 'make check-fm-s1a Pinned test identity and signature regressions' 'make test-fm-s1a Independent FM-S1a byte/signature cross-check; FM_S1A_REPORT=/new/report.json' 'make check-rir-build-probe Empty-run lowering adapter regressions' 'make test-rir-build-probe RIR_TOOLCHAIN=/prefix RIR_OUTPUT=/new/path' 'make test-rir-io-probe RIR_TOOLCHAIN=/prefix RIR_IO_OUTPUT=/new/path' 'make test-rir-stats-probe RIR_TOOLCHAIN=/prefix RIR_STATS_OUTPUT=/new/path' 'make test-rir-work1 RIR_TOOLCHAIN=/prefix RIR_WORK1_OUTPUT=/new/host-run' 'make test-task-commitment TASK_COMMITMENT_OUTPUT=/new/host-run' 'make check-task-authorization Local authorization/startup regressions; OpenSSL required' 'make check-task-replay Local causal journal/replay regressions' 'make test-task-work2 TASK_WORK2_PEER=user@B TASK_WORK2_A_HOST=A_LAN_IP TASK_WORK2_REMOTE_ROOT=/new/B/path TASK_WORK2_OUTPUT=/new/A/path' 'make check-funding-reservation Local test-asset policy/reservation regressions' 'make check-fixed-settlement Local exact-evidence/fixed test-settlement regressions' 'make check-settlement-recovery Local read-first settlement recovery regressions' 'make test-funding-work3 FUNDING_WORK3_PEER=user@B FUNDING_WORK3_A_HOST=A_LAN_IP FUNDING_WORK3_REMOTE_ROOT=/new/B/path FUNDING_WORK3_OUTPUT=/new/A/path' 'make workflow        Singlehost execution workflow' 'make status          Refresh evidence dashboard only' 'make manifests       Report SHA manifest checks DISABLED' 'make check-bq-boundaries Exact local B/Q countermodel regressions' 'make test-bq-boundaries BQ_REPORT=/new/report.json' 'make check-bq-calibration Exact local calibration/sensitivity regressions' 'make test-bq-calibration BQ_CALIBRATION_REPORT=/new/report.json' 'make check-bq-readiness Evidence review/lifecycle projection regressions' 'make test-bq-readiness BQ_READINESS_REPORT=/new/report.json' 'make test-bq-work4 BQ_WORK4_OUTPUT=/new/research-run' 'make package         Singlehost source archive; PACKAGE=/new/path.zip' 'See docs/development.md for scope and prerequisites.'

check: check-phase-d-contract check-fm-s3-results check-repository-hardening check-fm-s2 check-migration-evidence check-fm-s1b check-fm-s1a test-python check-bq-boundaries check-bq-calibration check-bq-readiness check-manifests check-profile-inventory check-license-coverage check-rir-build-probe check-rir-io-probe check-rir-stats-probe check-task-commitment check-task-authorization check-task-replay check-funding-reservation check-fixed-settlement check-settlement-recovery

.PHONY: check-docs
check-docs: check \
  test-profile-digest \
  test-profile-registration \
  test-profile-references \
  test-registration-rules \
  test-method-matrices \
  test-creation-bindings \
  test-selection-assets \
  test-commitment-bindings \
  test-runtime-bindings \
  test-fm-decision-replay \
  test-phase-d-envelope \
  test-bound-creation \
  test-deployment-revocation

.PHONY: check-study
check-study:
	$(PYTHON) -B -m unittest discover -s tests/study -v
	$(PYTHON) -B scripts/check-study.py $(STUDY_ARGS)

test: check check-build-environment test-test-controls test-singlehost test-multinode test-authority test-claim-codec test-fm-s1a test-fm-s1b test-rir-independent

test-python:
	$(PYTHON) -B -m unittest discover -s tests/verification_model -v
	$(PYTHON) -B -m unittest discover -s tests/verification_profile -v
	$(PYTHON) -B -m unittest discover -s tests/workflow -v

test-singlehost:
	bash experiments/aclt-minimal-verifier-state3/scripts/run-ubuntu.sh

test-multinode:
	mkdir -p "$(REPORT_DIR)"
	ACLT_REPORT_DIR="$(abspath $(REPORT_DIR))" $(PYTHON) -B experiments/aclt-multinode-admission/check.py

build-worker:
	mkdir -p experiments/aclt-minimal-verifier-state3/build
	$(CXX) -std=c++17 -O2 -Wall -Wextra -Werror experiments/aclt-minimal-verifier-state3/cpp/worker.cpp -o experiments/aclt-minimal-verifier-state3/build/worker

build-worker-ci:
	mkdir -p "$(dir $(CI_WORKER))"
	$(CXX) -std=c++17 -O2 -Wall -Wextra -Werror experiments/aclt-minimal-verifier-state3/cpp/worker.cpp -o "$(CI_WORKER)"

test-authority: build-worker-ci
	ACLT_AUTHORITY_WORKER="$(CI_WORKER)" $(PYTHON) -B experiments/aclt-authority-admission/check.py

workflow:
	$(PYTHON) -B scripts/aclt-flow.py run

status:
	$(PYTHON) -B scripts/aclt-flow.py status

manifests:
	$(PYTHON) -B scripts/update-manifests.py

check-manifests:
	$(PYTHON) -B scripts/update-manifests.py --check

package: check-manifests
	$(PYTHON) -B scripts/package-singlehost.py "$(PACKAGE)"

.PHONY: check-profile-inventory
check-profile-inventory:
	$(PYTHON) -B scripts/check-profile-inventory.py

.PHONY: check-license-coverage
# An unpacked source archive has no .git and is verified with this same
# target, so strict git mode is requested only when a checkout is present.
check-license-coverage:
	$(PYTHON) -B scripts/check-license-coverage.py $(if $(wildcard .git),--require-git,)

.PHONY: test-claim-codec
test-claim-codec:
	$(PYTHON) -B scripts/check-claim-codec.py --report artifacts/claim-codec/cross-language.json

.PHONY: check-rir-build-probe test-rir-build-probe
check-rir-build-probe:
	$(PYTHON) -B -m unittest discover -s experiments/aclt-rir-build-probe/tests -v

test-rir-build-probe:
	$(PYTHON) -B experiments/aclt-rir-build-probe/build.py --toolchain "$(RIR_TOOLCHAIN)" --output "$(RIR_OUTPUT)"

.PHONY: check-rir-io-probe test-rir-io-probe
check-rir-io-probe:
	$(PYTHON) -B -m unittest discover -s experiments/aclt-rir-io-probe/tests -v

test-rir-io-probe:
	$(PYTHON) -B experiments/aclt-rir-io-probe/build.py --toolchain "$(RIR_TOOLCHAIN)" --output "$(RIR_IO_OUTPUT)"

.PHONY: check-rir-stats-probe test-rir-stats-probe
check-rir-stats-probe:
	$(PYTHON) -B -m unittest discover -s experiments/aclt-rir-stats-probe/tests -v

test-rir-stats-probe:
	$(PYTHON) -B experiments/aclt-rir-stats-probe/build.py --toolchain "$(RIR_TOOLCHAIN)" --output "$(RIR_STATS_OUTPUT)"

.PHONY: test-rir-work1
test-rir-work1:
	$(PYTHON) -B scripts/rir-work1.py build --toolchain "$(RIR_TOOLCHAIN)" --output "$(RIR_WORK1_OUTPUT)"

.PHONY: check-task-commitment test-task-commitment
check-task-commitment:
	$(PYTHON) -B -m unittest discover -s experiments/aclt-task-commitment/tests -v

test-task-commitment:
	$(PYTHON) -B experiments/aclt-task-commitment/probe.py --output "$(TASK_COMMITMENT_OUTPUT)"

.PHONY: check-task-authorization
check-task-authorization:
	$(PYTHON) -B -W error::ResourceWarning -m unittest discover -s experiments/aclt-task-authorization/tests -v

.PHONY: check-task-replay
check-task-replay:
	$(PYTHON) -B -W error::ResourceWarning -m unittest discover -s experiments/aclt-task-replay/tests -v

.PHONY: test-task-work2
test-task-work2:
	$(PYTHON) -B scripts/task-work2.py run --peer "$(TASK_WORK2_PEER)" --a-host "$(TASK_WORK2_A_HOST)" --remote-root "$(TASK_WORK2_REMOTE_ROOT)" --output "$(TASK_WORK2_OUTPUT)"

.PHONY: check-funding-reservation
check-funding-reservation:
	$(PYTHON) -B -W error::ResourceWarning -m unittest discover -s experiments/aclt-funding-reservation/tests -v

.PHONY: check-fixed-settlement
check-fixed-settlement:
	$(PYTHON) -B -W error::ResourceWarning -m unittest discover -s experiments/aclt-fixed-settlement/tests -v

.PHONY: check-settlement-recovery
check-settlement-recovery:
	$(PYTHON) -B -W error::ResourceWarning -m unittest discover -s experiments/aclt-settlement-recovery/tests -v

.PHONY: test-funding-work3
test-funding-work3:
	$(PYTHON) -B scripts/funding-work3.py run --peer "$(FUNDING_WORK3_PEER)" --a-host "$(FUNDING_WORK3_A_HOST)" --remote-root "$(FUNDING_WORK3_REMOTE_ROOT)" --output "$(FUNDING_WORK3_OUTPUT)"

.PHONY: check-bq-boundaries test-bq-boundaries
check-bq-boundaries:
	$(PYTHON) -B -m unittest discover -s tests/bq_boundaries -v

test-bq-boundaries:
	$(PYTHON) -B scripts/check-bq-boundaries.py --report "$(BQ_REPORT)"

.PHONY: check-bq-calibration test-bq-calibration
check-bq-calibration:
	$(PYTHON) -B -m unittest discover -s tests/bq_calibration -v

test-bq-calibration:
	$(PYTHON) -B scripts/check-bq-calibration.py --report "$(BQ_CALIBRATION_REPORT)"

.PHONY: check-bq-readiness test-bq-readiness
check-bq-readiness:
	$(PYTHON) -B -m unittest discover -s tests/bq_readiness -v

test-bq-readiness:
	$(PYTHON) -B scripts/check-bq-readiness.py --report "$(BQ_READINESS_REPORT)"

.PHONY: test-bq-work4
test-bq-work4:
	$(PYTHON) -B scripts/bq-work4.py run --output "$(BQ_WORK4_OUTPUT)"

.PHONY: check-fm-s1a test-fm-s1a
check-fm-s1a:
	$(PYTHON) -B -m unittest discover -s tests/formal_migration -p "test_foundation.py" -v

test-fm-s1a:
	$(PYTHON) -B scripts/check-fm-s1a.py $(if $(FM_S1A_REPORT),--report "$(FM_S1A_REPORT)",)

.PHONY: check-fm-s1b test-fm-s1b
check-fm-s1b:
	$(PYTHON) -B -m unittest discover -s tests/formal_migration -p "test_policy.py" -v

test-fm-s1b:
	$(PYTHON) -B scripts/check-fm-s1b.py $(if $(FM_S1B_REPORT),--report "$(FM_S1B_REPORT)",)

.PHONY: test-minimal-verifier
test: test-minimal-verifier

test-minimal-verifier:
	$(PYTHON) -B -m unittest discover -s experiments/aclt-minimal-verifier-baseline/tests -v

.PHONY: test-minimal-verifier-multivm
test-minimal-verifier-multivm:
	$(PYTHON) -B experiments/aclt-minimal-verifier-baseline/multivm.py run \
		--kernel "$(MULTIVM_KERNEL)" --output "$(MULTIVM_OUTPUT)" \
		$(if $(MULTIVM_SOLVE_BUDGET),--solve-budget "$(MULTIVM_SOLVE_BUDGET)",) \
		$(if $(MULTIVM_RECURSIVE),--recursive,) \
		$(if $(MULTIVM_GUESTS),--guests "$(MULTIVM_GUESTS)",) \
		$(if $(MULTIVM_LEAVES),--leaves "$(MULTIVM_LEAVES)",) \
		$(if $(MULTIVM_ACCEL),--accel "$(MULTIVM_ACCEL)",)

.PHONY: test-rir-independent
test-rir-independent:
	$(PYTHON) -B scripts/check-rir-independent.py $(if $(RIR_INDEPENDENT_REPORT),--report "$(RIR_INDEPENDENT_REPORT)",)

.PHONY: check-migration-evidence
check-migration-evidence:
	$(PYTHON) -B -m unittest discover -s tests/migration_evidence -v
	$(PYTHON) -B scripts/check-migration-evidence.py

.PHONY: check-fm-s2 test-fm-s2
check-fm-s2:
	$(PYTHON) -B -W error::ResourceWarning -m unittest discover -s tests/formal_migration -p "test_s2.py" -v

test-fm-s2:
	$(PYTHON) -B scripts/fm-s2-dualhost.py --peer "$(FM_S2_PEER)" --a-host "$(FM_S2_A_HOST)" --remote-root "$(FM_S2_REMOTE_ROOT)" --output "$(FM_S2_OUTPUT)"

.PHONY: check-repository-hardening check-build-environment test-test-controls verify-source
check-repository-hardening:
	$(PYTHON) -B scripts/check-environment.py
	$(PYTHON) -B -m unittest discover -s tests/repository_hardening -v
	$(PYTHON) -B scripts/check-repository-evidence.py

check-build-environment:
	$(PYTHON) -B scripts/check-environment.py --full

test-test-controls:
	$(PYTHON) -B scripts/check-test-controls.py --output "$(CURDIR)/artifacts/test-controls-$$(date +%s%N)"

verify-source:
	$(PYTHON) -B scripts/check-repository-evidence.py --repository "$(CURDIR)"

.PHONY: check-fm-s3-results
check-fm-s3-results:
	$(PYTHON) -B -m unittest discover -s tests/formal_migration -p test_s3_results.py -v

.PHONY: check-fm-s3-authority
check: check-fm-s3-authority
check-fm-s3-authority:
	$(PYTHON) -B -m unittest discover -s tests/formal_migration -p test_s3_authority.py -v

.PHONY: check-fm-s3-terminals
check: check-fm-s3-terminals
check-fm-s3-terminals:
	$(PYTHON) -B -m unittest discover -s tests/formal_migration -p test_s3_terminals.py -v

.PHONY: check-fm-public-evidence test-fm-public-evidence
check: check-fm-public-evidence
test: test-fm-public-evidence
check-fm-public-evidence:
	$(PYTHON) -B scripts/check-fm-public-evidence.py
test-fm-public-evidence:
	$(PYTHON) -B scripts/check-fm-public-evidence.py --replay

.PHONY: test-profile-digest
test: test-profile-digest
test-profile-digest:
	$(PYTHON) -B scripts/check-profile-digest.py --report artifacts/profile-digest/cross-language.json

.PHONY: test-profile-registration
test: test-profile-registration
test-profile-registration:
	$(PYTHON) -B scripts/check-profile-registration.py --report artifacts/profile-registration/cross-language.json

.PHONY: test-profile-references
test: test-profile-references
test-profile-references:
	$(PYTHON) -B scripts/check-profile-references.py --report artifacts/profile-references/cross-language.json

.PHONY: test-registration-rules
test: test-registration-rules
test-registration-rules:
	$(PYTHON) -B scripts/check-registration-rules.py --report artifacts/registration-rules/cross-language.json

.PHONY: test-method-matrices
test: test-method-matrices
test-method-matrices:
	$(PYTHON) -B scripts/check-method-matrices.py --report artifacts/method-matrices/cross-language.json

.PHONY: test-creation-bindings
test: test-creation-bindings
test-creation-bindings:
	$(PYTHON) -B scripts/check-creation-bindings.py --report artifacts/creation-bindings/cross-language.json

.PHONY: test-selection-assets
test: test-selection-assets
test-selection-assets:
	$(PYTHON) -B scripts/check-selection-assets.py --report artifacts/selection-assets/cross-language.json

.PHONY: test-commitment-bindings
test: test-commitment-bindings
test-commitment-bindings:
	$(PYTHON) -B scripts/check-commitment-bindings.py --report artifacts/commitment-bindings/cross-language.json

.PHONY: test-runtime-bindings
test: test-runtime-bindings
test-runtime-bindings:
	$(PYTHON) -B scripts/check-runtime-bindings.py $(if $(RUNTIME_BINDINGS_REPORT),--report "$(RUNTIME_BINDINGS_REPORT)",)

.PHONY: test-decision-replay
test: test-decision-replay
test-decision-replay:
	$(PYTHON) -B scripts/check-decision-replay.py $(if $(DECISION_REPLAY_REPORT),--report "$(DECISION_REPLAY_REPORT)",)

.PHONY: test-fm-decision-replay
test: test-fm-decision-replay
test-fm-decision-replay:
	$(PYTHON) -B scripts/check-fm-decision-replay.py $(if $(FM_DECISION_REPLAY_REPORT),--report "$(FM_DECISION_REPLAY_REPORT)",)

.PHONY: check-phase-d-contract
check-phase-d-contract:
	$(PYTHON) -B scripts/check-phase-d-contract.py

.PHONY: test-phase-d-crosscheck
test: test-phase-d-crosscheck
test-phase-d-crosscheck:
	$(PYTHON) -B scripts/check-phase-d-crosscheck.py $(if $(PHASE_D_CROSSCHECK_REPORT),--report "$(PHASE_D_CROSSCHECK_REPORT)",)

.PHONY: test-phase-d-envelope
test: test-phase-d-envelope
test-phase-d-envelope:
	$(PYTHON) -B scripts/check-phase-d-envelope.py $(if $(PHASE_D_ENVELOPE_REPORT),--report "$(PHASE_D_ENVELOPE_REPORT)",)

.PHONY: test-bound-creation
test: test-bound-creation
test-bound-creation:
	$(PYTHON) -B scripts/check-bound-creation.py $(if $(BOUND_CREATION_REPORT),--report "$(BOUND_CREATION_REPORT)",)

.PHONY: test-deployment-revocation
test: test-deployment-revocation
test-deployment-revocation:
	$(PYTHON) -B scripts/check-deployment-revocation.py $(if $(DEPLOYMENT_REVOCATION_REPORT),--report "$(DEPLOYMENT_REVOCATION_REPORT)",)
