# Top-level entry points for the reproducer.
# Run `make help` for the full list.

.PHONY: help setup image build bench tune all clean

REPRODUCER_IMAGE ?= llama2c-avx2-reproducer:latest
export REPRODUCER_IMAGE

help:
	@echo "Targets:"
	@echo "  make setup    Clone karpathy/llama2.c and download stories15M.bin"
	@echo "  make image    Build the reproducer Docker image (oneAPI + libs)"
	@echo "  make build    3-step PGO build → llama2.c/run_icx_pgo"
	@echo "  make bench    Run validated config 10x, report median tok/s"
	@echo "  make tune     Re-run round-3 narrow Optuna sweep (40 trials × 10 runs)"
	@echo "  make all      setup + image + build + bench"
	@echo "  make clean    Remove built binaries and Optuna DBs"

setup:
	bash scripts/setup.sh

image:
	docker build --network=host -t $(REPRODUCER_IMAGE) docker/

build: setup
	bash scripts/build_pgo.sh

bench:
	bash scripts/bench.sh

tune: setup
	@if [ ! -x "$(or $(LLAMA2C_SRC),llama2.c)/run_icx_pgo" ]; then \
	  echo "ERROR: run_icx_pgo not found. Run 'make build' first." >&2; \
	  exit 1; \
	fi
	cd scripts && \
	  LLAMA2C_SRC=$(or $(LLAMA2C_SRC),$(PWD)/llama2.c) \
	  LLAMA2C_MODEL=$(or $(LLAMA2C_MODEL),$(PWD)/llama2.c/stories15M.bin) \
	  python3 tune3.py --trials 40 --runs-per-trial 10

all: setup image build bench

clean:
	rm -f llama2.c/run_icx_pgo llama2.c/run_icx_pgo_gen
	rm -rf llama2.c/pgo_profile
	rm -f scripts/optuna*.db scripts/trials*.jsonl
	rm -rf scripts/bin_cache scripts/bin_cache2
