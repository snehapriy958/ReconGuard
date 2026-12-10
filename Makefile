PYTHON ?= .venv/Scripts/python.exe
SEED ?= 42
DATA_TIMEOUT ?= 1800
TRAIN_TIMEOUT ?= 3600
TEST_TIMEOUT ?= 3600

.PHONY: a2-prep a2-train a2-calibrate a2-test a2-fresh-test a2-report a2-throughput a2-legacy a2-all a2-ngram-prep a2-ngram-train a2-ngram-calibrate a2-ngram-test a2-ngram-all verify

# Each split is a separate process with its own 1800-second timeout and log.
a2-prep:
	$(PYTHON) benchmarks/run_bounded.py --timeout-seconds 14400 --log logs/a2_prepare_all.log -- $(PYTHON) benchmarks/prepare_a2_batches.py --seed $(SEED) --split-timeout-seconds $(DATA_TIMEOUT)

a2-train:
	$(PYTHON) benchmarks/run_bounded.py --timeout-seconds $(TRAIN_TIMEOUT) --log logs/a2_train_realistic.log -- $(PYTHON) benchmarks/train_a2_models.py --dataset realistic --seed $(SEED)
	$(PYTHON) benchmarks/run_bounded.py --timeout-seconds $(TRAIN_TIMEOUT) --log logs/a2_train_structural_enriched.log -- $(PYTHON) benchmarks/train_a2_models.py --dataset structural_enriched --seed $(SEED)

a2-calibrate:
	$(PYTHON) benchmarks/run_bounded.py --timeout-seconds $(TRAIN_TIMEOUT) --log logs/a2_calibrate_realistic.log -- $(PYTHON) benchmarks/calibrate_a2_thresholds.py --dataset realistic --seed $(SEED)
	$(PYTHON) benchmarks/run_bounded.py --timeout-seconds $(TRAIN_TIMEOUT) --log logs/a2_calibrate_structural_enriched.log -- $(PYTHON) benchmarks/calibrate_a2_thresholds.py --dataset structural_enriched --seed $(SEED)

# Test scripts are one-shot; a rerun requires an explicit --allow-repeat override.
a2-test:
	$(PYTHON) benchmarks/run_bounded.py --timeout-seconds $(TEST_TIMEOUT) --log logs/a2_test_realistic.log -- $(PYTHON) benchmarks/evaluate_a2_test.py --dataset realistic --seed $(SEED)
	$(PYTHON) benchmarks/run_bounded.py --timeout-seconds $(TEST_TIMEOUT) --log logs/a2_test_structural_enriched.log -- $(PYTHON) benchmarks/evaluate_a2_test.py --dataset structural_enriched --seed $(SEED)

# Reproduces the post-choice clean batches, evaluates each dataset once, and renders README evidence.
# Use ALLOW_REPEAT=--allow-repeat only to override an existing one-shot sentinel; the override is logged.
a2-fresh-test:
	$(PYTHON) benchmarks/run_bounded.py --timeout-seconds 14400 --log logs/a2_fresh_test_all.log -- $(PYTHON) benchmarks/run_a2_fresh_test.py $(ALLOW_REPEAT)

a2-report:
	$(PYTHON) benchmarks/run_bounded.py --timeout-seconds 120 --log logs/a2_assemble_report.log -- $(PYTHON) benchmarks/build_model_evidence.py

a2-throughput:
	$(PYTHON) benchmarks/run_bounded.py --timeout-seconds 1800 --log logs/a2_throughput.log -- $(PYTHON) benchmarks/measure_a2_inference_throughput.py

a2-legacy:
	$(PYTHON) benchmarks/run_bounded.py --timeout-seconds 180 --log logs/a2_legacy_ci.log -- $(PYTHON) benchmarks/write_legacy_v1_ci.py

a2-ngram-prep:
	$(PYTHON) benchmarks/run_bounded.py --timeout-seconds 14400 --log logs/a2_prepare_ngram.log -- $(PYTHON) benchmarks/prepare_a2_batches.py --seed $(SEED) --embedding-backend fallback_ngram_hash --split-timeout-seconds $(DATA_TIMEOUT)

a2-ngram-train:
	$(PYTHON) benchmarks/run_bounded.py --timeout-seconds $(TRAIN_TIMEOUT) --log logs/a2_train_ngram_realistic.log -- $(PYTHON) benchmarks/train_a2_models.py --dataset realistic --seed $(SEED) --embedding-backend fallback_ngram_hash
	$(PYTHON) benchmarks/run_bounded.py --timeout-seconds $(TRAIN_TIMEOUT) --log logs/a2_train_ngram_enriched.log -- $(PYTHON) benchmarks/train_a2_models.py --dataset structural_enriched --seed $(SEED) --embedding-backend fallback_ngram_hash

a2-ngram-calibrate:
	$(PYTHON) benchmarks/run_bounded.py --timeout-seconds $(TRAIN_TIMEOUT) --log logs/a2_calibrate_ngram_realistic.log -- $(PYTHON) benchmarks/calibrate_a2_thresholds.py --dataset realistic --seed $(SEED) --embedding-backend fallback_ngram_hash
	$(PYTHON) benchmarks/run_bounded.py --timeout-seconds $(TRAIN_TIMEOUT) --log logs/a2_calibrate_ngram_enriched.log -- $(PYTHON) benchmarks/calibrate_a2_thresholds.py --dataset structural_enriched --seed $(SEED) --embedding-backend fallback_ngram_hash

a2-ngram-test:
	$(PYTHON) benchmarks/run_bounded.py --timeout-seconds $(TEST_TIMEOUT) --log logs/a2_test_ngram_realistic.log -- $(PYTHON) benchmarks/evaluate_a2_test.py --dataset realistic --seed $(SEED) --embedding-backend fallback_ngram_hash
	$(PYTHON) benchmarks/run_bounded.py --timeout-seconds $(TEST_TIMEOUT) --log logs/a2_test_ngram_enriched.log -- $(PYTHON) benchmarks/evaluate_a2_test.py --dataset structural_enriched --seed $(SEED) --embedding-backend fallback_ngram_hash

a2-ngram-all: a2-ngram-prep a2-ngram-train a2-ngram-calibrate a2-ngram-test

a2-all: a2-prep a2-train a2-calibrate a2-test a2-ngram-all a2-throughput a2-legacy a2-report

verify:
	$(PYTHON) benchmarks/run_bounded.py --timeout-seconds 900 --log logs/pytest_a2_final.log -- $(PYTHON) -m pytest -q
	$(PYTHON) benchmarks/run_bounded.py --timeout-seconds 300 --log logs/frontend_a2_final.log --cwd frontend -- cmd.exe /d /s /c npm test
