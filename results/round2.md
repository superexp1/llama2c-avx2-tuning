# Optuna round 2 — expanded knobs (100 trials × 5 runs)

Round-2 search adds 10 more knobs on top of round 1 (22 total: 13 compile + 9
runtime), most importantly making `OMP_NUM_THREADS`, `KMP_LIBRARY`, and
`KMP_HOT_TEAMS_*` searchable.

## Headline

| Config | 10-run median tok/s | Δ vs manual |
|---|---:|---:|
| Manual hand-tune (`run_icx_omp` + `KMP_AFFINITY=fine,compact,1,0`) | 1247 | baseline |
| Round 1 (`run_icx_omp_tuned` + `KMP_BLOCKTIME=100`) | 1263 | +1.3% |
| **Round 2 (`run_icx_omp_tuned2` + trial-73 env)** | **1340** | **+7.5%** |

Round 2's best 5-run trial showed 1807 tok/s, but 10-run validation
brought it back to 1340. The 5-run sample was top-heavy — round-2
improved both median *and* peak, not just peak.

## Parameter importance (round 2, fANOVA)

| Knob | Importance | Round-1 importance | Verdict |
|---|---:|---:|---|
| **`threads`** | **50.2%** | (fixed at 24) | **The biggest knob round 1 missed.** |
| **`KMP_LIBRARY`** | **28.9%** | (not searched) | **Second biggest miss.** |
| `fp_model` | 8.5% | 11.7% | — |
| `imf_domain_exclusion` | 3.2% | 0.8% | — |
| `omp_schedule` | 1.8% | (not searched) | small |
| `omp_dynamic` | 1.0% | 0.1% | — |
| `align_loops` | 0.9% | — | small |
| `kmp_blocktime` | 0.8% | 75.0% | **Dominated round 1 because the rest was fixed; now drops to noise floor.** |
| `unroll_threshold` | 0.5% | 1.4% | — |
| `opt_prefetch` | 0.5% | — | small |
| `slp_threshold` | 0.5% | — | small |
| Everything else | < 0.5% | — | — |

### Why `kmp_blocktime` dropped from 75% → 0.8%

Round 1 hardcoded the rest of the environment, so `KMP_BLOCKTIME=0` was
free to catastrophically crash the throughput (508 median at BT=0) and
that was almost the only thing varying enough to matter. Round 2 dropped
the `BT=0` option (since round 1 showed it was bad) and added two new
heavy-hitter knobs (`threads`, `KMP_LIBRARY`) — so blocktime's relative
importance fell.

This is the standard "feature importance" trap: importance is relative
to the noise floor created by *other* variation, not an intrinsic
property of the knob.

## Per-knob breakdowns (medians, all round-2 trials)

### `threads` (the big new lever)

| Value | n | Median | Max |
|---:|---:|---:|---:|
| 16 | 6 | 877 | 1059 |
| **20** | 29 | **1576** | 1759 |
| **24** | 50 | 1318 | **1807** |
| 28 | 8 | 1095 | 1428 |
| 32 | 7 | **42** | 175 |

**24 has the highest peak**, but **20 has the highest median**. At 32
threads (all P-core SMT + all E-cores), throughput collapses to 42
tok/s. This is the libiomp5 hybrid-scheduling problem at full
saturation: E-cores can't keep up, threads on E-cores hold barriers,
P-core threads stall. 28t shows the start of the cliff.

### `KMP_LIBRARY`

| Value | n | Median | Max |
|---|---:|---:|---:|
| **turnaround** | 36 | **1505** | 1807 |
| throughput | 56 | 1239 | 1807 |
| serial | 8 | 277 | 303 |

`turnaround` is libiomp5's quick-block mode. For llama2.c's bursty
parallel regions (matmul fires once per transformer layer per token),
turnaround beats throughput because the wake-up latency is lower than
the spin-cost. `serial` forces single-thread execution, hence the
crash.

### Other notable knobs

| Knob | Winning value | Median at winner | Median at default |
|---|---|---:|---:|
| `KMP_HOT_TEAMS_MODE` | 0 (non-default) | 1448 | 1239 |
| `KMP_HOT_TEAMS_MAX_LEVEL` | 2 | 1322 | 1160 |
| `OMP_SCHEDULE` | auto | 1551 | 1212 (dynamic,8) |
| `-fno-semantic-interposition` | on | 1331 | 1037 |
| `-mprefer-vector-width=256` | 256 | 1359 | 1042 (=128) |
| `-falign-loops=N` | 64 | 1551 | 1191 (=16) |
| `-mtune=` | native | 1539 | 1031 (=alderlake) |
| `-mllvm -slp-threshold=N` | -1 | 1558 | 1239 (=-3 default) |
| `-qopt-prefetch=N` | 4 | 1378 | 1031 (=2) |

The `-mtune=alderlake` regression is interesting — Alder Lake (12th gen)
and Raptor Lake (13th gen, this CPU) share microarchitecture but the
ICX tuning model for Alder Lake is conservative on FMA bandwidth.
`-mtune=native` lets ICX read CPUID and apply Raptor-Lake-specific
heuristics.

## Validated best config

```
# compile (-> run_icx_omp_tuned2)
icx -O3 -xCORE-AVX2 -mtune=generic -ffast-math \
    -fimf-precision=low -fimf-domain-exclusion=15 \
    -mllvm -unroll-threshold=300 -mllvm -inline-threshold=225 \
    -mllvm -force-vector-interleave=4 -mllvm -slp-threshold=-3 \
    -qopt-zmm-usage=high -qopt-prefetch=4 \
    -mprefer-vector-width=256 \
    -falign-loops=64 -falign-functions=64 \
    -funroll-loops -flto -fno-semantic-interposition \
    run.c -lm -qopenmp -o run_icx_omp_tuned2

# runtime
OMP_NUM_THREADS=24
KMP_AFFINITY=granularity=thread,compact,1,0
KMP_BLOCKTIME=1
KMP_LIBRARY=throughput
KMP_HOT_TEAMS_MODE=1
KMP_HOT_TEAMS_MAX_LEVEL=2
OMP_SCHEDULE=auto
OMP_DYNAMIC=false
OMP_WAIT_POLICY=passive
```

10-run median: **1340 tok/s** (1187 min, 1470 max).

Note: the per-knob medians suggest `KMP_LIBRARY=turnaround` might do
even better than `throughput`, but trial-73 was the best 5-run sample
and it used `throughput`. The two configs are very close at the peak;
the difference probably comes from interactions with `KMP_HOT_TEAMS_*`.
For a final answer, a follow-up 10-run sweep of just those few knobs
would settle it.

## Lessons

1. **Search space matters more than trial count.** Round 1 had 60 trials
   and saturated; round 2 had 100 trials with 9 more knobs and gained
   real ground. If you're stuck on a tuning curve, add new dimensions
   before adding trials.
2. **`OMP_NUM_THREADS` is not a fixed pre-condition.** Hardcoding 24
   threads in round 1 was wrong — 20 has the better median, and 32
   tanks. Always make it tunable on hybrid CPUs.
3. **`KMP_LIBRARY` is underrated.** Most OpenMP tuning guides skip it.
   For bursty short-region workloads (LLM inference, raytracing,
   request handlers), `turnaround` is often better than the default
   `throughput`.
4. **Importance scores depend on the search space.** A knob that looks
   75%-important in one sweep can drop to noise floor when other knobs
   become searchable. Don't over-interpret single-sweep importances.
5. **5-run samples per trial are still noisy.** Round-2's 1807 peak
   dropped to 1340 in 10-run validation. For final reporting, validate
   the top 3–5 trials with ≥10 runs each.
6. **PGO and source-level changes were not searched.** The 1340 →
   probably 1500+ headroom from PGO is unaddressed by this sweep.

## Files

Paths are relative to the repo root.

| File | Purpose |
|---|---|
| [`scripts/tune.py`](../scripts/tune.py) | Round 1 driver |
| [`scripts/tune2.py`](../scripts/tune2.py) | Round 2 driver (this) |
| [`data/round2_trials.jsonl`](../data/round2_trials.jsonl) | Per-trial JSON log |
| [`data/results.csv`](../data/results.csv) | All three rounds merged into one tabular file (filter by `round=2`) |
| [`results/round1.md`](round1.md) | Round 1 analysis |

The SQLite study (`optuna2.db`) and cached binaries (`bin_cache2/`)
are regenerated locally; neither is committed.

## What to try next

- **PGO**: `-fprofile-generate` → run stories15M once → `-fprofile-use`.
  Expected gain: 10–20% over the round-2 best.
- **`numactl -C 0-15` to lock to P-cores**: would isolate the hybrid
  scheduling problem entirely, possibly let us scale better at 16t.
- **`-static-intel`**: bake libiomp5/libimf/libsvml into the binary so
  it runs on the host without docker. Cosmetic, no perf change.
- **A round-3 sweep narrowed to the hot region**: fix the architectural
  knobs at the round-2 best, sweep only `KMP_LIBRARY × KMP_HOT_TEAMS_* ×
  OMP_SCHEDULE × threads={20,22,24}` with 10-run validation per trial.
  Would settle the turnaround-vs-throughput question.
