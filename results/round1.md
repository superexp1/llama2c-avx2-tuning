# Optuna sweep — llama2.c ICX on 13900K @ 24 threads

60-trial TPE search over ICX compile flags + libiomp5 runtime env.
Objective = median tok/s across 3 runs of `run.c -s 42 -n 256 -i "Once upon
a time in a quiet forest"` against `stories15M.bin`. Target: 24 threads.

## Search space

| Knob | Type | Values |
|---|---|---|
| `fp_model` | compile | `-ffast-math`, `-fp-model=fast`, `-fp-model=precise` |
| `unroll_threshold` | compile (`-mllvm`) | 150, 300, 500, 1000 |
| `inline_threshold` | compile (`-mllvm`) | 225, 500, 1000 |
| `vec_interleave` | compile (`-mllvm -force-vector-interleave`) | 1, 2, 4 |
| `imf_precision` | compile | high, medium, low |
| `imf_domain_exclusion` | compile | 0, 3, 7, 15 |
| `funroll_loops` | compile (`-funroll-loops` on/off) | bool |
| `flto` | compile (`-flto`) | bool |
| `zmm_usage` | compile (`-qopt-zmm-usage`) | low, high (no effect on AVX2 — included as null knob) |
| `kmp_affinity` | runtime | `none`, `fine,compact,1,0`, `fine,scatter`, `fine,compact`, `thread,compact,1,0` |
| `kmp_blocktime` | runtime | 0, 1, 10, 100, 200 (default 200ms) |
| `omp_dynamic` | runtime | true, false |
| `omp_wait_policy` | runtime | active, passive |

## Parameter importance (fANOVA)

| Knob | Importance |
|---|---:|
| **`kmp_blocktime`** | **75.0%** |
| `fp_model` | 11.7% |
| `kmp_affinity` | 2.7% |
| `zmm_usage` | 2.4% |
| `flto` | 2.2% |
| `imf_precision` | 1.7% |
| `unroll_threshold` | 1.4% |
| `vec_interleave` | 1.3% |
| `imf_domain_exclusion` | 0.8% |
| `inline_threshold` | 0.6% |
| `omp_dynamic` / `omp_wait_policy` / `funroll_loops` | <0.2% each |

### Main takeaway

**The runtime env dwarfs compile flags.** Once you're at `-O3 -xCORE-AVX2`
with SVML on, additional `-mllvm` knob-fiddling adds < 2% each. The single
biggest lever is `KMP_BLOCKTIME` (75% of the variance) followed by the
floating-point model.

## Per-knob medians

### KMP_BLOCKTIME (in ms — how long libiomp5 spins after each parallel region)

| Value | n | Median tok/s | Max | Notes |
|---:|---:|---:|---:|---|
| 0   | 6  | 508 | 625 | **Catastrophic** — blocks immediately, every parallel region pays a wake-up cost |
| 1   | 28 | 1205 | 1428 | Sweet spot for *light* per-region work |
| 10  | 6  | 1101 | 1459 | Top of 3-run distribution; noisy in 10-run validation |
| 100 | 16 | 1159 | 1331 | **Best 10-run median** (validated separately) |
| 200 | 4  | 1088 | 1378 | libiomp5 default — fine |

The 200ms default is fine. The trap is `KMP_BLOCKTIME=0` which collapses
throughput. Setting `KMP_BLOCKTIME=1` or `100` is marginally better, but
choosing depends on whether the OMP regions are short bursts (use 1) or
sustained loops (use 100).

### fp_model

| Value | n | Median | Max |
|---|---:|---:|---:|
| `-fp-model=fast` | 45 | **1166** | 1459 |
| `-ffast-math` | 7 | 1113 | 1331 |
| `-fp-model=precise` | 8 | 712 | 801 |

`-fp-model=fast` is ~5% faster than `-ffast-math` on average and has
better worst-case behavior. Confirms the earlier hand-tuning finding —
ICX's `-fp-model=fast` is calibrated for its codegen+libiomp5+SVML stack,
while `-ffast-math` adds aggressive reassociation that produces slightly
worse 24t scheduling on the 13900K hybrid.

### KMP_AFFINITY

| Value | n | Median | Max |
|---|---:|---:|---:|
| `granularity=thread,compact,1,0` | 31 | **1216** | 1459 |
| `granularity=fine,compact,1,0`   | 5  | 1187 | 1331 |
| `granularity=fine,scatter`       | 13 | 1107 | 1331 |
| `none` (default placement)       | 5  | 956  | 1094 |
| `granularity=fine,compact`       | 6  | 780  | 1239 |

`thread,compact,1,0` and `fine,compact,1,0` are equivalent in effect on
this CPU (`thread` is the more current spelling of `fine`). The
unqualified `compact` (no `,1,0` permutation) hurts at 24 threads.

## Best trial (3-run, raw Optuna result)

```
median tok/s: 1459

# compile
icx -O3 -xCORE-AVX2 -fp-model=fast \
    -fimf-precision=low -fimf-domain-exclusion=3 \
    -mllvm -unroll-threshold=500 \
    -mllvm -inline-threshold=500 \
    -mllvm -force-vector-interleave=4 \
    -qopt-zmm-usage=high \
    run.c -lm -qopenmp -o run_icx_omp_tuned

# runtime
OMP_NUM_THREADS=24
KMP_AFFINITY=granularity=thread,compact,1,0
KMP_BLOCKTIME=10
OMP_DYNAMIC=true
OMP_WAIT_POLICY=active
```

## 10-run validation (what actually holds up)

The 3-run trial sampled a lucky high (1459). With 10-run medians:

| Binary | Env | Median | Min | Max |
|---|---|---:|---:|---:|
| `run_icx_omp_tuned` | Optuna env (BT=10)    | 1187 | 1107 | 1271 |
| `run_icx_omp_tuned` | BT=100                | **1263** | 1159 | 1407 |
| `run_icx_omp_tuned` | BT=1                  | 1209 |  995 | 1378 |
| `run_icx_omp` (-ffast-math) | KMP_AFF=fine,compact,1,0 only | 1247 | 1152 | 1397 |
| `run_icx_omp` (-ffast-math) | Optuna env | 1159 | 1113 | 1331 |

### Validated best

```
# Binary: -fp-model=fast tuned compile flags
icx -O3 -xCORE-AVX2 -fp-model=fast \
    -fimf-precision=low -fimf-domain-exclusion=3 \
    -mllvm -unroll-threshold=500 -mllvm -inline-threshold=500 \
    -mllvm -force-vector-interleave=4 \
    -qopt-zmm-usage=high \
    run.c -lm -qopenmp -o run_icx_omp_tuned

# Env (validated on 10 runs)
OMP_NUM_THREADS=24
KMP_AFFINITY=granularity=thread,compact,1,0
KMP_BLOCKTIME=100      # the safe default-like value, not BT=10 from the lucky trial
```

→ 1263 tok/s median (1159 min, 1407 max).

That's **~1% better** than my hand-tuned 1247. Optuna found something
real but the marginal gain over the manually-tuned config is small.

## Lessons

1. **Most of the value comes from a handful of knobs.** `KMP_BLOCKTIME` +
   `fp_model` + `KMP_AFFINITY` together account for ~90% of the variance.
   The other 10 knobs each contribute < 2%.
2. **3-run trial samples are too noisy for fine-tuning.** Optuna's "best"
   was a 3-run lucky draw. A 10-run validation moved the answer to a
   different `KMP_BLOCKTIME` value. For final answers, use ≥ 10 runs
   per config.
3. **Optuna picked the same shape as hand-tuning.** `-fp-model=fast`,
   `KMP_AFFINITY=*,compact,1,0`, AVX2 codegen — TPE converged to the
   same region as the human-found config. The compile-flag knobs Optuna
   added on top (`unroll-threshold=500`, `inline-threshold=500`,
   `vec-interleave=4`) gave a marginal but real ~1.5% bump on top of
   default `-O3`.
4. **Compile-flag tuning is mostly noise** at this scope. Big wins are
   in `-march`, `-mavx2`, `-mfma`, `-fp-model=fast` — the macro choices.
   `-mllvm` micro-tuning is in the noise floor for a 1041-line program.

## Files

Paths are relative to the repo root.

| File | Purpose |
|---|---|
| [`scripts/tune.py`](../scripts/tune.py) | Optuna driver for round 1 |
| [`data/round1_trials.jsonl`](../data/round1_trials.jsonl) | Per-trial JSON log (samples, env, flags) |
| [`data/results.csv`](../data/results.csv) | All three rounds merged into one tabular file (filter by `round=1`) |

The SQLite study (`optuna.db`) and the cached binaries (`bin_cache/`)
are regenerated locally when you re-run `scripts/tune.py`; neither is
committed (see [`.gitignore`](../.gitignore)).

## Reproducing / extending

```
bash scripts/setup.sh                       # one-time: clone llama2.c + download model
python3 scripts/tune.py --trials 100 --runs-per-trial 10 --target-threads 24
```

Resume from existing study (just rerun with more trials — `load_if_exists=True`
in the script). View the study live in optuna-dashboard:

```
optuna-dashboard sqlite:///optuna.db
```
