#!/usr/bin/env bash
# scripts/bench.sh — run the validated final config 10 times, report median.
#
# Paths default to ./llama2.c and ./llama2.c/stories15M.bin (relative to the
# repo root). Run scripts/setup.sh + scripts/build_pgo.sh first to populate
# the binary and the model file. Override with LLAMA2C_SRC / LLAMA2C_MODEL
# env vars if you keep them elsewhere.
#
# Prints min / median / mean / max tok/s.
set -euo pipefail

REPO_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
LLAMA_SRC="${LLAMA2C_SRC:-${REPO_ROOT}/llama2.c}"
LLAMA_MODEL="${LLAMA2C_MODEL:-${LLAMA_SRC}/stories15M.bin}"

IMAGE="${REPRODUCER_IMAGE:-llama2c-avx2-reproducer:latest}"
RUNS="${RUNS:-10}"
BINARY="${BINARY:-run_icx_pgo}"

if [[ ! -x "${LLAMA_SRC}/${BINARY}" ]]; then
  echo "ERROR: ${LLAMA_SRC}/${BINARY} not found." >&2
  echo "Build it first: make build" >&2
  exit 1
fi
if [[ ! -f "${LLAMA_MODEL}" ]]; then
  echo "ERROR: ${LLAMA_MODEL} not found. Run 'make setup' first." >&2
  exit 1
fi

MODEL_DIR="$(dirname "${LLAMA_MODEL}")"
MODEL_NAME="$(basename "${LLAMA_MODEL}")"

echo "==> Running ${BINARY} with the validated config, ${RUNS} runs"
docker run --rm \
  -v "${LLAMA_SRC}":/work \
  -v "${MODEL_DIR}":/data \
  -e OMP_NUM_THREADS=22 \
  -e KMP_AFFINITY=granularity=thread,compact,1,0 \
  -e KMP_BLOCKTIME=10 \
  -e KMP_LIBRARY=turnaround \
  -e KMP_HOT_TEAMS_MODE=0 \
  -e KMP_HOT_TEAMS_MAX_LEVEL=1 \
  -e OMP_SCHEDULE=static \
  -e OMP_DYNAMIC=false \
  -e OMP_WAIT_POLICY=passive \
  "${IMAGE}" bash -c "
    cd /work
    for i in \$(seq 1 ${RUNS}); do
      ./${BINARY} /data/${MODEL_NAME} -s 42 -n 256 \
        -i 'Once upon a time in a quiet forest' 2>&1 | \
        grep 'achieved tok/s' | awk '{print \$NF}'
    done | sort -n | awk '
      { a[n++]=\$1 }
      END {
        s=0; for(i=0;i<n;i++) s+=a[i]
        printf \"min=%.1f  median=%.1f  mean=%.1f  max=%.1f  (n=%d)\\n\", \
               a[0], a[int(n/2)], s/n, a[n-1], n
      }'
"
