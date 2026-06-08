#!/bin/bash
# scripts/bench_avx2.sh
#
# ----------------------------------------------------------------------------
# This is the 3-way GCC / Clang / ICX comparison harness used by BENCHMARK.md.
# It is NOT the main reproducer for this repo (use `make bench` for that).
#
# PREREQUISITES (NOT auto-built by this script):
#   - You must build six binaries in $CWD before running this:
#       run_gcc, run_gcc_omp,
#       run_clang, run_clang_omp,
#       run_icx, run_icx_omp
#     See the "Rebuilding the binaries from scratch" section in BENCHMARK.md
#     for the exact compile commands per binary.
#   - You must have stories15M.bin mounted at /data/stories15M.bin.
#   - run_clang_omp needs the host's libomp from llvm-14 bind-mounted at
#     /usr/lib/llvm-14/lib (see BENCHMARK.md "Reproducing" section).
#
# If those prerequisites aren't met you'll see ./run_<x>: No such file or
# directory and the awk pipeline will fail. That's expected — this script
# is a measurement tool, not a build tool.
#
# To run the main reproducer (validated 11x speedup) instead, use:
#     make bench
# ----------------------------------------------------------------------------
#
# ICX OMP runs use KMP_AFFINITY=granularity=fine,compact,1,0 to pin threads
# (avoids 13900K hybrid-scheduling variance under -ffast-math at high thread
# counts). GCC and Clang OMP runs use default placement — they regress under
# GOMP_CPU_AFFINITY for reasons specific to libgomp.
set -e
MODEL=/data/stories15M.bin
SEED=42; N_TOKENS=256
PROMPT="Once upon a time in a quiet forest"
RUNS=5

bench_one() {
  local label="$1"; shift
  local samples=()
  for i in $(seq 1 $RUNS); do
    local tps=$("$@" $MODEL -s $SEED -n $N_TOKENS -i "$PROMPT" 2>&1 | grep "achieved tok/s" | awk '{print $NF}')
    samples+=("$tps")
  done
  local sorted=($(printf "%s\n" "${samples[@]}" | sort -n))
  local mid=$((${#sorted[@]} / 2))
  printf "%-30s  median=%-8.2f  min=%-8.2f  max=%-8.2f\n" "$label" "${sorted[$mid]}" "${sorted[0]}" "${sorted[-1]}"
}

cd /work
echo "=== 1 thread ==="
bench_one "run_gcc"            ./run_gcc
bench_one "run_clang"          ./run_clang
bench_one "run_icx"            ./run_icx
for T in 4 8 16 24; do
  echo
  echo "=== $T threads (ICX pinned via KMP_AFFINITY) ==="
  OMP_NUM_THREADS=$T bench_one "run_gcc_omp"     ./run_gcc_omp
  OMP_NUM_THREADS=$T bench_one "run_clang_omp"   ./run_clang_omp
  OMP_NUM_THREADS=$T KMP_AFFINITY=granularity=fine,compact,1,0 bench_one "run_icx_omp" ./run_icx_omp
done
