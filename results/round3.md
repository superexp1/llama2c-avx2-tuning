# Optuna round 3 — narrow + PGO + 10-run validation

Round 3 fixes the architectural compile flags at round-2 best, adds PGO,
and uses 10 runs per trial for proper validation. Result: **1576 tok/s**
median, +26% over manual hand-tune.

## Final results progression

| Stage | 10-run median | Cum. Δ |
|---|---:|---:|
| Manual `-ffast-math` + `KMP_AFFINITY=fine,compact,1,0` | 1247 | — |
| Round 1 (60 trials, 13 knobs, 3-run/trial) | 1263 | +1.3% |
| Round 2 (100 trials, 26 knobs, 5-run/trial) | 1340 | +7.5% |
| Round 2 binary + PGO (same env) | 1322 | +6.0% |
| **Round 3 (40 trials, 10-run/trial, PGO binary)** | **1576** | **+26.4%** |

10-run spread of the round-3 best: min 1368, max 1807, mean 1534.

## Validated best configuration

### Compile (already saved as `run_icx_pgo`)

Two-step PGO build:

```
# Step 1: instrument
icx -O3 -xCORE-AVX2 -mtune=generic -ffast-math \
    -fimf-precision=low -fimf-domain-exclusion=15 \
    -fprofile-generate=./pgo_profile \
    -mprefer-vector-width=256 \
    -falign-loops=64 -falign-functions=64 \
    -funroll-loops -fno-semantic-interposition \
    run.c -lm -qopenmp -o run_icx_pgo_gen

# Run with diverse inputs to collect branch profile:
LLVM_PROFILE_FILE=./pgo_profile/profile-%p.profraw ./run_icx_pgo_gen stories15M.bin -s 42 -n 256 ...
LLVM_PROFILE_FILE=./pgo_profile/profile-%p.profraw ./run_icx_pgo_gen stories15M.bin -s 100 -n 256 ...
LLVM_PROFILE_FILE=./pgo_profile/profile-%p.profraw ./run_icx_pgo_gen stories15M.bin -s 200 -n 512 ...

# Merge profiles:
llvm-profdata merge -output=./pgo_profile/default.profdata ./pgo_profile/*.profraw

# Step 2: final build with profile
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
```

### Runtime

```
OMP_NUM_THREADS=22
KMP_AFFINITY=granularity=thread,compact,1,0
KMP_BLOCKTIME=10
KMP_LIBRARY=turnaround
KMP_HOT_TEAMS_MODE=0
KMP_HOT_TEAMS_MAX_LEVEL=1
OMP_SCHEDULE=static
OMP_DYNAMIC=false
OMP_WAIT_POLICY=passive
```

## Round-3 parameter importance

| Knob | Importance |
|---|---:|
| **`threads`** | **75.6%** |
| `kmp_blocktime` | 13.0% |
| `omp_schedule` | 8.5% |
| `kmp_hot_teams_max_level` | 1.3% |
| `kmp_hot_teams_mode` | 1.1% |
| `kmp_library` | 0.4% |

`threads` is the dominant factor once noise is controlled. `KMP_LIBRARY`
collapsed to 0.4% importance because TPE locked onto `turnaround` early
— but the per-knob median table shows turnaround beats throughput, just
not by enough to dominate when the rest of the env is matched.

## Per-knob medians (round 3, 40 trials × 10-run)

### threads

| Value | n | Median | Max |
|---:|---:|---:|---:|
| **22** | 14 | **1417** | **1736** |
| 24 | 21 | 1397 | 1616 |
| 20 | 5 | 1190 | 1282 |

22 threads wins both median and max. 24 was the round-2 default. 20 was
the round-2 high-median pick but rounds 3's narrower env-sweep shows it's
not actually optimal here.

### KMP_BLOCKTIME

| Value | n | Median | Max |
|---:|---:|---:|---:|
| **10** | 8 | **1428** | **1736** |
| 100 | 18 | 1392 | 1552 |
| 1 | 5 | 1378 | 1438 |
| 200 (default) | 9 | 1354 | 1466 |

Round 2 had BT=1 in the best trial; round 3 with 10-run validation says
BT=10 is consistently better. The libiomp5 default of 200 is the worst
of all sampled values.

### OMP_SCHEDULE

| Value | n | Median | Max |
|---|---:|---:|---:|
| **static** | 22 | **1418** | **1736** |
| dynamic,8 | 7 | 1387 | 1552 |
| guided | 5 | 1383 | 1438 |
| auto | 6 | 1253 | 1461 |

Static schedule wins. Round 2 found `auto` best but that was with
different threads/library/hot-teams. With round-3's narrow sweep,
`static` is consistently top — which makes sense: every OMP region in
`run.c` is a parallel matmul whose work is perfectly uniform per
thread; `auto` introduces unnecessary work-stealing overhead.

### KMP_LIBRARY

| Value | n | Median | Max |
|---|---:|---:|---:|
| **turnaround** | 30 | **1400** | **1736** |
| throughput | 10 | 1385 | 1552 |

Turnaround wins by a hair on median, more on max. Bursty parallel
regions (one matmul per layer per token) hit the wake-up cost more
often than the spin-cost, favoring turnaround's quick-block strategy.

### KMP_HOT_TEAMS_MODE

| Value | n | Median | Max |
|---:|---:|---:|---:|
| **0** | 31 | **1397** | **1736** |
| 1 | 9 | 1345 | 1461 |

Counterintuitive: the default (`MODE=0`, no hot-team caching) beats
caching. Hot teams help when many similar `#pragma omp parallel`
regions fire with the same thread count — but `run.c` only has 2-3
such regions, so the caching overhead exceeds its benefit.

### KMP_HOT_TEAMS_MAX_LEVEL

| Value | n | Median | Max |
|---:|---:|---:|---:|
| **1** | 23 | **1397** | **1736** |
| 2 | 17 | 1387 | 1616 |

Consistent with above: less hot-team machinery is better here.

## Things tried this batch (all 3 "what's left")

### 1. P-core lock (taskset -c 0-15)

```
taskset -c 0-15 ./run_icx_omp_tuned2  OMP_NUM_THREADS=16
```

10-run: median 1026 tok/s. **Worse** than 24t with E-cores (1340).
Hypothesis rejected — E-cores do contribute net throughput once the
runtime is properly tuned. P-core lock doesn't help.

### 2. PGO

3-step build: `-fprofile-generate` → run on diverse seeds/prompts →
`llvm-profdata merge` → `-fprofile-use`.

| Binary | Env | 10-run median |
|---|---|---:|
| `run_icx_omp_tuned2` (no PGO) | round-2 env | 1296 |
| `run_icx_pgo` (PGO) | round-2 env | 1322 |
| `run_icx_pgo` (PGO) | round-3 env | **1576** |

PGO with the round-2 env: **+2.0%**. PGO + round-3 env tuning together:
**+22%** over round-2 best. Most of the gain is from the env, not PGO
itself — but PGO is a free additive +2% that also tightens minimum.

### 3. Round-3 narrow sweep

40 trials, 6 knobs (`threads`, `kmp_library`, `kmp_hot_teams_*`,
`omp_schedule`, `kmp_blocktime`), 10-run validation per trial.

Result above. Single biggest reason it found more than round 2:
**10-run validation** instead of 5-run. The 5-run sample was selecting
on noise, not signal.

## Lessons (full sweep across rounds 1-3)

1. **More runs per trial > more trials.** Round 1 had 60 trials × 3 runs
   = 180 evaluations and found 1263. Round 3 had 40 × 10 = 400 evals and
   found 1576. Optuna's TPE is robust to fewer trials if signal-to-noise
   per trial is high.
2. **Importance scores are sweep-specific, not absolute.** `KMP_BLOCKTIME`
   was 75% important in round 1, 0.8% in round 2, 13% in round 3 — same
   knob, three answers depending on what else was searchable.
3. **The biggest mistakes were knob *omissions*, not bad searches.**
   Round 1 hardcoded `threads=24`; that single fixed knob was costing
   ~5% throughput. Always make `OMP_NUM_THREADS` searchable.
4. **PGO yields are modest on matmul-bound code.** llama2.c spent most
   of its cycles in `matmul`'s tight FMA loop, which PGO has little to
   improve — branches are already well-predicted. Branchier code
   (interpreters, parsers, web servers) would see 10-20%.
5. **Manual tuning got 95% of the way.** Hand-tuned 1247 vs optimal 1576
   = ~80% of the headroom. The remaining 20% required broad search
   over knobs a human wouldn't try without a search tool — particularly
   `threads=22`, `KMP_LIBRARY=turnaround`, `KMP_HOT_TEAMS_MODE=0`.
6. **The 13900K's E-cores are useful for short-burst parallel work**
   when the runtime is properly tuned. Locking to P-cores is a
   ~22% throughput loss here.

## Files

Paths are relative to the repo root.

| File | Purpose |
|---|---|
| [`scripts/tune.py`](../scripts/tune.py) | Round 1 driver |
| [`scripts/tune2.py`](../scripts/tune2.py) | Round 2 driver |
| [`scripts/tune3.py`](../scripts/tune3.py) | Round 3 driver (narrow + 10-run, this) |
| [`scripts/build_pgo.sh`](../scripts/build_pgo.sh) | 3-step PGO build producing `run_icx_pgo` |
| [`scripts/bench.sh`](../scripts/bench.sh) | 10-run validated bench with the round-3 env applied |
| [`data/round1_trials.jsonl`](../data/round1_trials.jsonl), [`round2_trials.jsonl`](../data/round2_trials.jsonl), [`round3_trials.jsonl`](../data/round3_trials.jsonl) | Per-trial JSON logs |
| [`data/results.csv`](../data/results.csv) | All three rounds merged into one tabular file |
| [`results/round1.md`](round1.md), [`round2.md`](round2.md) | Earlier-round analyses |

The SQLite studies (`optuna*.db`), the flag-hash binary caches
(`bin_cache*/`), and the `pgo_profile/` directory are regenerated
locally on re-run; none are committed (see [`.gitignore`](../.gitignore)).

## What's *actually* left

- **Source rewrite of matmul** using AVX2 intrinsics directly (vs the
  current `#pragma omp parallel for` over a scalar inner loop). Expected
  +20–40% on top of all current tuning. Out of scope for "compile-flag
  tuning" — this is a code change.
- **Quantization**: `runq.c` should get a similar tuning pass once a q
  model is available.
- **Larger model (TinyLlama 1.1B)**: would shift the bottleneck from
  matmul to memory bandwidth; tuning answers may differ.
- **AVX-512 emulation via Intel SDE**: can test what the AVX-512 path
  would look like even though the 13900K can't run it natively.
