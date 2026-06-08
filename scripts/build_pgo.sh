#!/usr/bin/env bash
# scripts/build_pgo.sh — three-step PGO build for run_icx_pgo.
#
# 1. Build instrumented binary with -fprofile-generate.
# 2. Run on 3 diverse seeds/prompts to collect a representative branch profile.
# 3. Merge the .profraw files with llvm-profdata.
# 4. Rebuild with -fprofile-use applied.
#
# Paths default to ./llama2.c and ./llama2.c/stories15M.bin (relative to the
# repo root). Override with LLAMA2C_SRC / LLAMA2C_MODEL env vars if needed.
# Run scripts/setup.sh first to populate those defaults.
#
# Produces:
#   $LLAMA_SRC/run_icx_pgo  — the final PGO-optimized binary

set -euo pipefail

REPO_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
LLAMA_SRC="${LLAMA2C_SRC:-${REPO_ROOT}/llama2.c}"
LLAMA_MODEL="${LLAMA2C_MODEL:-${LLAMA_SRC}/stories15M.bin}"

if [[ ! -f "${LLAMA_SRC}/run.c" ]]; then
  echo "ERROR: ${LLAMA_SRC}/run.c not found. Run 'make setup' first." >&2
  exit 1
fi
if [[ ! -f "${LLAMA_MODEL}" ]]; then
  echo "ERROR: ${LLAMA_MODEL} not found. Run 'make setup' first." >&2
  exit 1
fi

IMAGE="${REPRODUCER_IMAGE:-llama2c-avx2-reproducer:latest}"
MODEL_DIR="$(dirname "${LLAMA_MODEL}")"
MODEL_NAME="$(basename "${LLAMA_MODEL}")"

echo "==> Step 1/4: build instrumented run_icx_pgo_gen"
docker run --rm \
  -v "${LLAMA_SRC}":/work \
  "${IMAGE}" bash -c '
    cd /work
    mkdir -p pgo_profile
    icx -O3 -xCORE-AVX2 -mtune=generic -ffast-math \
        -fimf-precision=low -fimf-domain-exclusion=15 \
        -fprofile-generate=./pgo_profile \
        -mprefer-vector-width=256 \
        -falign-loops=64 -falign-functions=64 \
        -funroll-loops -fno-semantic-interposition \
        run.c -lm -qopenmp -o run_icx_pgo_gen
'

echo "==> Step 2/4: run instrumented binary on diverse seeds"
docker run --rm \
  -v "${LLAMA_SRC}":/work \
  -v "${MODEL_DIR}":/data \
  "${IMAGE}" bash -c "
    cd /work
    rm -f pgo_profile/*.profraw
    LLVM_PROFILE_FILE=./pgo_profile/profile-%p.profraw \
      ./run_icx_pgo_gen /data/${MODEL_NAME} -s 42  -n 256 -i 'Once upon a time in a quiet forest' > /dev/null
    LLVM_PROFILE_FILE=./pgo_profile/profile-%p.profraw \
      ./run_icx_pgo_gen /data/${MODEL_NAME} -s 100 -n 256 -i 'The dragon flew over'               > /dev/null
    LLVM_PROFILE_FILE=./pgo_profile/profile-%p.profraw \
      ./run_icx_pgo_gen /data/${MODEL_NAME} -s 200 -n 512 -i 'A little robot'                     > /dev/null
"

echo "==> Step 3/4: merge .profraw -> default.profdata"
docker run --rm \
  -v "${LLAMA_SRC}":/work \
  "${IMAGE}" bash -c '
    cd /work
    /opt/intel/oneapi/2026.0/bin/compiler/llvm-profdata merge \
      -output=./pgo_profile/default.profdata ./pgo_profile/*.profraw
'

echo "==> Step 4/4: final build with -fprofile-use"
docker run --rm \
  -v "${LLAMA_SRC}":/work \
  "${IMAGE}" bash -c '
    cd /work
    icx -O3 -xCORE-AVX2 -mtune=generic -ffast-math \
        -fimf-precision=low -fimf-domain-exclusion=15 \
        -fprofile-use=./pgo_profile/default.profdata \
        -mllvm -unroll-threshold=300 -mllvm -inline-threshold=225 \
        -mllvm -force-vector-interleave=4 -mllvm -slp-threshold=-3 \
        -qopt-prefetch=4 -qopt-zmm-usage=high \
        -mprefer-vector-width=256 \
        -falign-loops=64 -falign-functions=64 \
        -funroll-loops -flto -fno-semantic-interposition \
        run.c -lm -qopenmp -o run_icx_pgo
'

echo
echo "Built: ${LLAMA_SRC}/run_icx_pgo"
ls -lh "${LLAMA_SRC}/run_icx_pgo"
