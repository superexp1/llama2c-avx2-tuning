# AMD EPYC 7B13 (Zen 3, 64C/128T) — cross-vendor tuning

Companion to [`round3.md`](round3.md) (the Intel i9-13900K narrative). Same
workload (`run.c`, `stories15M.bin`, `seed=42 -n 256`, same prompt). Same
methodology (10-run validated medians). Different silicon.

## Headline

| Hardware | Best stack (no code changes) | Median tok/s | Peak |
|---|---|---:|---:|
| Intel i9-13900K (Raptor Lake) | ICX-portable + libomp17 + 24t pin | 1,576 | 1,807 |
| **AMD EPYC 7B13 (Zen 3)** | **gcc + libalmfast + chrt -f 99 + 24t pin=0-47** | **3,789** | **3,940** |

EPYC delivers **2.50× the Intel 13900K** for this workload on a clean
system. Both CPUs are AVX2-bound (AVX-512 fused off on Raptor Lake and
absent on Zen 3 — Zen 4 changes this).

## Hardware

| Spec | bigbox | megabox |
|---|---|---|
| CPU | Intel i9-13900K | AMD EPYC 7B13 |
| Uarch | Raptor Cove (P) + Gracemont (E) | Zen 3 |
| Cores / threads | 8P + 16E = 24 / 32 logical | 64 / 128 logical |
| Max boost | 5.8 GHz (P) / 4.3 GHz (E) | 3.54 GHz |
| L2 per core | 2 MB (P), 4 MB shared (E pool) | 512 KB |
| L3 total | 36 MB shared | 256 MB (32 MB × 8 CCDs) |
| Memory | 2× DDR5-5600 (≈90 GB/s) | 8× DDR4-3200 (≈200 GB/s) |
| TDP | 125W base / 253W max | 240W |
| NUMA | 1 node | 1 node (NPS1 BIOS) |
| OS | Ubuntu 24.04 | Ubuntu 22.04 |

## Cross-vendor compiler shootout (24t pin=0-47, 10-run medians)

| Compiler | Binary | 1t tok/s | 24t tok/s | Notes |
|---|---|---:|---:|---|
| gcc 11.4 (Ubuntu) | run_gcc_omp | 309 | 2,592 | scalar libm by default; `-ffast-math` → libmvec |
| gcc 16.1 (built from source) | run_gcc16_omp | 314 | 2,558 | no measurable improvement over gcc 11 for this workload |
| clang 21 (Ubuntu) | run_clang_omp | 304 | 864 | libomp 14 scaling issues |
| clang 22.1.7 (LLVM upstream) | run_clang22_omp | 302 | 2,463 | newer codegen + libomp 22, still ~30% behind ICX |
| AOCC 17 (LLVM 17 + AMD tuning) | run_aocc_omp | 304 | 2,432 | AMD's own compiler — codegen trails ICX |
| **ICX 2026 portable** (`-mavx2 -mfma` no `-xCORE-AVX2`) | run_icx_omp_portable | 311 | 3,229 | Intel's compiler runs on AMD with full perf when Intel-CPU runtime check disabled |
| **gcc + libalmfast linked** | run_gcc_libalm_omp | 304 | **3,789** | the best stack on AMD |

### Why "ICX-portable" works on AMD

ICX defaults to `-xCORE-AVX2` which embeds an Intel-CPUID runtime check that
errors out on `AuthenticAMD`. Rebuilding with `-mavx2 -mfma` (vendor-neutral)
drops the check while keeping the same code generation — SVML, FMA scheduling,
loop transforms all unchanged. Same binary runs full-speed on Zen 3.

## OpenMP runtime shootout (ICX-portable binary, 24t pin=0-47)

The OpenMP runtime is a 17% lever once you've picked a reasonable compiler:

| Runtime | Origin | Size | tok/s | Δ vs default |
|---|---|---:|---:|---:|
| libgomp 11 (gcc native) | GNU | — | 2,592 | baseline |
| **LLVM libomp 14** | Ubuntu `libomp5-14` apt package | ~1 MB | 2,897 | +12% |
| Intel libiomp5 2026 | oneAPI 2026 | 2.7 MB | 3,177 | +23% |
| **LLVM libomp 22** | LLVM upstream (6 days old) | ~1 MB | 3,339 | +29% |
| **AOCC libomp 17** | AMD-tuned LLVM 17 | 1.3 MB | 3,456 | +33% |

LLVM libomp 22, Intel libiomp5 2026, and AOCC libomp 17 are all 12-year-divergent
forks of the same 2013-era Intel libiomp5 codebase. They've effectively
re-converged within ~10% of each other. Ubuntu's stock libomp-14 is the only
laggard.

## Math library impact (largest single lever)

### Single thread

| Variant | 1t tok/s | Δ |
|---|---:|---:|
| gcc -O3 (scalar libm) | 88.6 | baseline |
| gcc -O3 -ffast-math (libmvec `_ZGVdN8v_expf`) | 301 | **+240% (3.40×)** |
| gcc -O3 -ffast-math + libalmfast linked | 306 | +245% |
| ICX -O3 -ffast-math (libsvml statically linked) | 312 | +252% |

**Vectorizing `expf` is the single largest performance lever on this workload.**
Single `-ffast-math` flag = 3.4× single-thread speedup. The choice among vector
math implementations (libmvec vs libalmfast vs libsvml) is a 4% spread.

### 24 threads pin=0-47

| Build | Math lib | Median tok/s |
|---|---|---:|
| gcc -O3 (scalar libm) | libm only | 1,042 |
| gcc -O3 -ffast-math | libmvec | 2,592 |
| **gcc -O3 -ffast-math + `-lalmfast -lalm`** | libmvec + AMD's `__expf_finite` | **3,789** |
| ICX-portable | libsvml | 3,229 |

### Why libalmfast helps gcc so much

`libalmfast.so` exports `expf` as a **weak symbol** aliased to `amd_fastexpf`
(AMD's optimized fast scalar). When linked before libm, the dynamic linker
resolves the scalar-tail expf calls to AMD's faster implementation. The
vectorized hot loop still uses libmvec's `_ZGVdN8v_expf` — both wins stack.

## System tuning matrix (post-reboot, ICX-portable + libomp17 + 24t pin=0-47)

| Tweak | Median | vs baseline | Notes |
|---|---:|---:|---|
| Baseline | 3,177 | — | |
| + `chrt -f 99` (SCHED_FIFO) | 2,814 | **-11% REGRESSION** | hurts libomp17 (spinning under FIFO) |
| + mimalloc | 2,940 | -7% | runtime-init cost > thread-pool savings |
| + jemalloc | 2,775 | -13% | worst on libomp17 |
| `GLIBC_TUNABLES=glibc.malloc.arena_max=1:glibc.malloc.tcache_count=0` | +1-2% | reduces glibc malloc mutex contention | |

| Tweak | Median (gcc + libalmfast) | Δ |
|---|---:|---:|
| Baseline | 3,789 | — |
| + `chrt -f 99` | 3,789 | 0% (peak +2%) |
| + mimalloc | not tested at this peak | — |

### Notable system-level findings

1. **THP=always hurts this workload by 15%.** Stories15M is 58 MB — small
   working set. Aggressive huge-page promotion adds kernel compaction overhead
   that exceeds TLB-miss savings. **Use `THP=madvise` for sub-100 MB working
   sets.**

2. **Disabling deep C-states (`cpupower idle-set -D 2`) hurts boost.** When
   idle cores stay in C0/C1 they dissipate ~20-40W of base power, reducing
   the boost budget for active cores. **Leave C-states enabled** unless
   you have a specific latency-sensitive reason.

3. **`KMP_HOT_TEAMS_MODE=1` regressed.** Programs with ≤3 distinct
   `#pragma omp parallel` regions don't amortize the hot-team caching cost.
   Same finding as on bigbox.

4. **`chrt -f 99` is runtime-dependent.** Helps libgomp (modest), hurts
   libomp (significant). The libgomp `GOMP_SPINCOUNT` yields to the kernel
   scheduler much sooner than libiomp5's spin loop under
   `KMP_LIBRARY=throughput`. SCHED_FIFO + a spinning thread = deadlock
   waiting for the spin-loop quantum to expire.

5. **`mitigations=off`** (kernel cmdline) was already on for these
   measurements. Real impact unknown — would need a reboot with
   `mitigations=auto` to A/B.

## Two finds from the diagnostic side-quest

### `/tmp` wipe footgun

We were running `ICX-portable` with `LD_LIBRARY_PATH=/tmp/runtimes/aocc17`
to swap in AOCC's libomp 17 as a stand-in for the system `libiomp5.so`.
On reboot, systemd-tmpfiles wiped `/tmp` and we lost the override symlinks.
The next bench loaded the system fallback (LLVM libomp 14 via Ubuntu's
`libomp5-14` compatibility shim) and silently underperformed by 15%.

**Lesson**: always put `.so` overrides on persistent FS, or in
`/etc/tmpfiles.d` so systemd recreates them on boot.

### Session-drift accumulation

Mid-session our same exact binary measured 15% slower than morning. We
tried:
- `echo 3 > /proc/sys/vm/drop_caches`
- `echo 1 > /proc/sys/vm/compact_memory`
- `swapoff -a && swapon -a`
- Reverting THP/swappiness/C-state changes

**None recovered the morning baseline.** Only a full reboot did. After
reboot, gcc + libalmfast actually hit a new peak (3,789 vs morning's 3,397).
The accumulated state lives somewhere outside what sysctl exposes —
likely some combination of CPPC/pstate driver state, slab fragmentation,
or HWP boost-budget bookkeeping.

**Lesson**: long-running tuning sessions degrade their own measurements.
For honest benchmark numbers on a workstation, reboot between major
configuration changes.

## Per-architecture normalized comparison

| Metric | bigbox (13900K) | megabox (7B13) | EPYC / Intel |
|---|---:|---:|---:|
| 1-thread (-ffast-math) | 294 | 304 | 1.03× |
| Tuned multi-thread peak | 1,576 | **3,789** | **2.41×** |
| Threads at peak | 22 | 24 | 1.09× |
| Logical CPUs available | 32 | 128 | 4× |
| **Utilization at peak** | 69% | 19% | EPYC has 4× headroom |
| **tok/s per thread** | 71.6 | 158 | **2.21×** |
| Max boost clock | 5.80 GHz | 3.54 GHz | 0.61× |
| **tok/s per (thread × GHz)** | 14.3 | **44.6** | **3.12×** |
| TDP | 253W max | 240W | similar |
| **tok/s per W (TDP)** | 6.2 | **15.8** | **2.55×** |
| L3 total | 36 MB | 256 MB | 7.1× |
| Approx retail price | $589 | $2,500-$11,500 | up to 20× more |
| **tok/s per $ (low estimate)** | **2.67** | 1.52 | 0.57× |
| **tok/s per $ (high estimate)** | 2.67 | 0.33 | 0.12× |

### What the normalized numbers say

- **Per clock cycle, Zen 3 does 3.12× the work** of Raptor Cove for this
  workload. The factor isn't FMA throughput (both have 2× 256-bit FMA per
  core) — it's L3 cache headroom and memory bandwidth: EPYC's 8 CCDs each
  have 32 MB of L3 with independent paths to memory.
- **Per watt, EPYC delivers 2.55× more tokens.** At sustained peak power.
- **Per dollar, bigbox dominates.** Even at the low end of EPYC pricing,
  the 13900K is 1.75× more cost-efficient. Server SKUs with retail pricing
  push this to 8× in favor of Intel.

## Final recipes

### Best on AMD EPYC 7B13

```bash
# Compile once
gcc -O3 -march=znver3 -mavx2 -mfma -funroll-loops -ffast-math \
    -L/opt/AMD/aocc-compiler-5.2.0/lib -lalmfast -lalm \
    -Wl,-rpath,/opt/AMD/aocc-compiler-5.2.0/lib \
    -fopenmp run.c -lm -fopenmp -o run_gcc_libalm_omp

# Runtime
OMP_NUM_THREADS=24
OMP_PROC_BIND=close
OMP_PLACES=cores
OMP_SCHEDULE=static
OMP_DYNAMIC=false
GOMP_SPINCOUNT=30000

chrt -f 99 taskset -c 0-47 ./run_gcc_libalm_omp \
    stories15M.bin -s 42 -n 256 -i "Once upon a time in a quiet forest"
```

→ **3,789 tok/s median, 3,940 peak.** Requires AOCC installed (for libalmfast).

### Best portable AMD recipe (no AOCC required)

```bash
gcc -O3 -march=znver3 -mavx2 -mfma -funroll-loops -ffast-math \
    -fopenmp run.c -lm -fopenmp -o run_gcc_omp

OMP_NUM_THREADS=24 OMP_PROC_BIND=close OMP_PLACES=cores OMP_SCHEDULE=static
taskset -c 0-47 ./run_gcc_omp ...
```

→ ~2,592 tok/s median. The cheapest deployment, only gcc required.

### Best on Intel 13900K

See [round3.md](round3.md). ICX + AOCC libomp17 + 24t @ KMP_AFFINITY,
median 1,576.

## Things not tested (likely productive future work)

1. **`runq.c`** (int8 quantized) — would need a quantized stories15M model
   file (not in the karpathy repo). Likely +50-100% on this CPU.
2. **libxsmm JIT'd matmul kernel** — drop-in replacement for the scalar
   `#pragma omp parallel for` inner loop. Likely lands near AVX2 FMA ceiling.
3. **Top-K softmax** — code change but small; current full-vocab softmax is
   meaningful per-token serial work.
4. **Larger model (TinyLlama 1.1B+)** — would shift bottleneck to DRAM
   bandwidth where EPYC's 8-channel DDR4 advantage compounds.
5. **AVX-512 emulation via Intel SDE** — can verify how much of the gap is
   AVX-512-shaped (Zen 4 Genoa, Granite Rapids).
6. **NPS=4 BIOS** on EPYC — would expose 4 NUMA nodes for memory locality;
   useful for larger models, neutral here.

## Files

- `scripts/setup.sh` (in this repo) — clones llama2.c, downloads model
- `scripts/build_pgo.sh` — Intel 13900K PGO build pipeline
- `scripts/bench.sh` — runs the validated 13900K config
- This file — AMD EPYC 7B13 results

The reproducer scripts in this repo target Intel; the AMD recipes above
are honest measurements to copy into your build process. The `gcc -lalmfast`
recipe needs only AOCC's runtime install (the compiler isn't required to
*use* libalmfast).
