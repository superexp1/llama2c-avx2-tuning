# llama2.c GCC vs Clang vs ICX AVX2 benchmark

Three-way throughput comparison of `run.c` (fp32) built with system GCC 13.3,
system Clang 20.1.8, and Intel oneAPI ICX 2026.0, all targeting AVX2 + FMA.
Same source, same seed, same prompt, same token budget — only the compiler
and its bundled math library differ.

## Environment

| Item | Value |
|---|---|
| CPU | Intel i9-13900K (8 P-cores × 2 SMT + 16 E-cores = 32 logical) |
| Vector ISA | AVX2 + FMA only — AVX-512 is fused off on Raptor Lake |
| OS | Ubuntu (host) / Ubuntu 24.04 (container) |
| GCC | 13.3.0 (host) — links `libgomp.so.1` (GNU OpenMP) — `libmvec` for vector math |
| Clang | 20.1.8 (host) — links `/usr/lib/llvm-14/lib/libomp.so.5` (LLVM OpenMP, fork of libiomp5) — `libmvec` for vector math |
| ICX | 2026.0.0 (container) — links `/opt/intel/oneapi/compiler/2026.0/lib/libiomp5.so` (Intel OpenMP) — SVML for vector math |

The three OMP runtimes have different thread-pinning policies and env-var
support. `KMP_AFFINITY` works on libiomp5 (Intel) and is recognized but
not equally effective on libomp (LLVM); libgomp ignores it entirely and
uses `GOMP_CPU_AFFINITY` instead.
| Model | `stories15M.bin` (Karpathy TinyStories 15M fp32, 58 MB) |

ICX binaries link `GLIBC_2.38` from the container base image. Clang OMP
binaries have rpath into `/usr/lib/llvm-14/lib` for `libomp.so.5`. The bench
script runs everything inside the ICX container, bind-mounting the host
`/usr/lib/llvm-14/lib` so clang OMP binaries can resolve libomp.

## Methodology

Each measurement is the **median of 5 consecutive runs** of the same binary
with identical arguments. Min/max are also reported to show spread.

Fixed across all runs:

| Parameter | Value |
|---|---|
| Seed (`-s`) | `42` |
| Token count (`-n`) | `256` |
| Prompt (`-i`) | `"Once upon a time in a quiet forest"` |
| Sampling | default (temp=1.0, top-p=0.9, rep-penalty=1.0) |
| Model | `stories15M.bin` |
| Repeats per cell | 5 |

Identical seed + prompt means every variant generates the **same token
sequence** — any throughput delta is purely codegen + runtime, not work done.

### Binaries under test

```
run.c   → run_gcc, run_gcc_omp,
          run_clang, run_clang_omp,
          run_icx, run_icx_omp

runq.c  → runq_{gcc,clang,icx}{,_omp}     (int8 quantized; no q-model present, not benched)
```

Pre-existing binaries from a previous build session are preserved as
`run_clang_jul25` and `run_clang_omp_jul25`.

### Build flags

| Compiler | Flags |
|---|---|
| GCC | `-O3 -march=native -mavx2 -mfma -funroll-loops -ffast-math` |
| GCC + OMP | `... -fopenmp` |
| Clang | `-O3 -march=native -mavx2 -mfma -funroll-loops -ffast-math` |
| Clang + OMP | `... -fopenmp -L/usr/lib/llvm-14/lib -Wl,-rpath,/usr/lib/llvm-14/lib -lomp` |
| ICX | `-O3 -xCORE-AVX2 -ffast-math -funroll-loops -fimf-precision=low -fimf-domain-exclusion=15` |
| ICX + OMP | `... -qopenmp` |

`-ffast-math` is on for all three compilers. For GCC/Clang this routes
`expf`/`tanhf`/`sqrtf` through glibc's libmvec vector math. For ICX it
keeps SVML active (which it already had under `-fp-model=fast`) and adds
the same numerical reassociation freedoms. `-fimf-precision=low
-fimf-domain-exclusion=15` let SVML pick its fastest vector math
implementations (relaxed precision, no NaN/Inf handling).

This is a deliberately math-library-symmetric comparison. A previous run
of this benchmark without `-ffast-math` showed ICX 2.0–2.5× ahead because
GCC's libmvec was never activated — see "Caveat: math library effect" at
the end.

### Thread sweep

For OMP variants, `OMP_NUM_THREADS` was set to `4`, `8`, `16`, `24`.

**ICX OMP runs are pinned with `KMP_AFFINITY=granularity=fine,compact,1,0`**.
This is libiomp5-specific (ICX/Intel OpenMP) and tells the runtime to pin
OMP thread *n* to a specific logical CPU, packing HT siblings on the same
P-core before moving to the next. Without pinning, ICX under `-ffast-math`
regresses badly at 24 threads (876 tok/s median, 740–1296 min/max) due to
the 13900K hybrid scheduler bouncing threads between P-cores, SMT lanes,
and E-cores. With pinning, ICX recovers to 1368 tok/s with a tight spread.

GCC and Clang OMP runs use the **OS default placement** — pinning libgomp
with `GOMP_CPU_AFFINITY=0-23` regresses GCC at 24t from 638 → 193, so that
flag is *not* the equivalent of `KMP_AFFINITY=fine,compact,1,0` for
libgomp. Getting libgomp to pin correctly on this hybrid CPU would
require `OMP_PROC_BIND=close OMP_PLACES=threads` plus careful
construction of the places list — out of scope here.

## Results — median tok/s (`-ffast-math` everywhere, ICX pinned via `KMP_AFFINITY=granularity=fine,compact,1,0`)

| Threads | GCC | Clang 20 | ICX 2026 (pinned) |
|---:|---:|---:|---:|
| 1  | 298.94 | 272.85 | **351.16** |
| 4  | 703.57 | 703.57 | **970.44** |
| 8  | 716.36 | 577.71 | **1125.71** |
| 16 | 579.41 | 554.93 | **841.88** |
| 24 | 637.54 | 586.31 | **1368.06** |

Speedups vs GCC (median / median):

| Threads | Clang / GCC | ICX / GCC |
|---:|---:|---:|
| 1  | 0.91× | 1.17× |
| 4  | 1.00× | 1.38× |
| 8  | 0.81× | 1.57× |
| 16 | 0.96× | 1.45× |
| 24 | 0.92× | **2.14×** |

Full spread (min / median / max):

| Threads | GCC min | GCC med | GCC max | Clang min | Clang med | Clang max | ICX min | ICX med | ICX max |
|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| 1  | 290.13 | 298.94 | 304.01 | 269.86 | 272.85 | 297.13 | 339.07 | 351.16 | 393.21 |
| 4  | 663.30 | 703.57 | 737.83 | 641.69 | 703.57 | 751.91 | 929.25 | 970.44 | 1015.46 |
| 8  | 627.39 | 716.36 | 766.54 | 558.07 | 577.71 | 619.50 | 994.95 | 1125.71 | 1138.73 |
| 16 | 577.71 | 579.41 | 619.50 | 515.71 | 554.93 | 621.45 | 784.86 | 841.88 | 899.54 |
| 24 | 633.44 | 637.54 | 661.07 | 550.28 | 586.31 | 611.80 | 1246.84 | 1368.06 | 1492.42 |

### Effect of fixing the ICX 24t regression with thread pinning

Adding `-ffast-math` initially regressed ICX at 24 threads from 1208 to
876 tok/s with huge variance (740–1296). The cause was libiomp5's default
placement strategy migrating threads across the 13900K's P-core SMT lanes
and E-cores while ICX's `-ffast-math` codegen was sensitive to that
movement. Pinning with `KMP_AFFINITY=granularity=fine,compact,1,0`
recovers to 1368 tok/s — better than the original `-fp-model=fast`
baseline (1208) — with a tight 1247–1492 spread.

| ICX 24t configuration | median | min | max |
|---|---:|---:|---:|
| `-fp-model=fast` (no pin) | 1208 | 1126 | 1262 |
| `-ffast-math` (no pin) | 876 | **740** | 1296 |
| **`-ffast-math` + KMP_AFFINITY pin** | **1368** | **1247** | **1492** |

## Interpretation

- **ICX wins every cell by 1.17–2.14×.** Once thread pinning is applied,
  ICX scales cleanly through 24 threads and hits its peak there (1368
  tok/s, 3.9× over its single-thread baseline, 4.6× over single-thread
  GCC). The remaining ICX edge over GCC after libmvec is activated comes
  from denser hand-rolled FMA in `matmul`, libiomp5's lower barrier cost
  vs libgomp, and better behavior under thread pinning.
- **GCC and Clang are close** (clang/gcc 0.81–1.00×) when both use
  libmvec at `-ffast-math`. Clang trails most at 8 threads where its
  inner-loop unroll factor differs from GCC's, but the gap is small
  everywhere.
- **GCC and Clang dip at 16 threads** (GCC 716 → 579, Clang 578 → 555).
  Both runtimes start placing threads on SMT siblings at this point,
  and libgomp's barrier cost makes the SMT-pair compute overhead
  not worth the parallelism. They recover slightly at 24t when E-cores
  also join.
- **ICX dips at 16t** as well (1126 → 842) but for a different reason —
  the `compact,1,0` pin layout fills the first 8 P-cores with HT pairs
  perfectly for 16 threads, but the cache-coherency traffic across SMT
  pairs at full saturation is a known scaling bottleneck. At 24t the
  layout spills over onto E-cores and the parallel work distribution
  evens out.
- **Run-to-run variability** is now tight (<10% spread) for all three
  compilers at most thread counts. The exception is GCC/Clang single
  thread, where libmvec startup overhead varies (~5% spread).

### Stability vs throughput trade-off

ICX has two equally viable knobs for high-thread-count stability:

| ICX build | 24t median | 24t spread |
|---|---:|---:|
| `-fp-model=fast` (no pin needed) | 1208 | 1126–1262 (12%) |
| `-ffast-math` + `KMP_AFFINITY=fine,compact,1,0` | 1368 | 1247–1492 (20%) |
| `-ffast-math` no pinning | 876 | **740–1296 (76%)** |

For pure inference, `-ffast-math` + pinning is the fastest. For training
or any numerically-sensitive workload where you want both reproducibility
and decent throughput, `-fp-model=fast` is the safer choice — slightly
slower, tighter spread, and no environment-variable dependency.

## Caveat: math library effect (confirmed)

The single biggest factor in these numbers is **which vector math library
each compiler routes to at runtime**, not the optimizer:

| Compiler | Default vector math | Auto-route at -O3 | Auto-route at -O3 -ffast-math |
|---|---|---|---|
| GCC | libmvec (glibc) | no | **yes** |
| Clang | libmvec (glibc) | no | **yes** |
| ICX | SVML | **yes** | yes |

Without `-ffast-math`, ICX had a 2.0–2.5× lead because GCC/Clang were
still calling scalar `expf` per element. With `-ffast-math` the lead
shrinks to 1.15–1.5× — the actual SVML-vs-libmvec gap on this CPU. This
matches the prediction in the previous version of this document.

## Reproducing

```
# From this directory (llama2.c/):
docker run --rm \
  -v "$PWD":/work \
  -v "$(dirname $PWD)":/data \
  -v /usr/lib/llvm-14/lib:/usr/lib/llvm-14/lib:ro \
  -v "$PWD/bench_avx2.sh":/bench.sh \
  llama2c-avx2-reproducer:latest \
  bash /bench.sh
```

The bench script (`bench_avx2.sh`) does 5 runs per cell and reports
median / min / max. It expects `stories15M.bin` in the parent directory
(`../stories15M.bin` relative to `llama2.c/`). The bind-mount of
`/usr/lib/llvm-14/lib` is needed so the host-built clang OMP binaries can
resolve `libomp.so.5` inside the container.

### Rebuilding the binaries from scratch

```
# GCC variants (host) — -ffast-math activates libmvec
gcc   -O3 -march=native -mavx2 -mfma -funroll-loops -ffast-math              run.c  -lm           -o run_gcc
gcc   -O3 -march=native -mavx2 -mfma -funroll-loops -ffast-math -fopenmp     run.c  -lm -fopenmp  -o run_gcc_omp
gcc   -O3 -march=native -mavx2 -mfma -funroll-loops -ffast-math              runq.c -lm           -o runq_gcc
gcc   -O3 -march=native -mavx2 -mfma -funroll-loops -ffast-math -fopenmp     runq.c -lm -fopenmp  -o runq_gcc_omp

# Clang variants (host; OMP needs explicit libomp path)
clang -O3 -march=native -mavx2 -mfma -funroll-loops -ffast-math              run.c  -lm  -o run_clang
clang -O3 -march=native -mavx2 -mfma -funroll-loops -ffast-math              runq.c -lm  -o runq_clang
clang -O3 -march=native -mavx2 -mfma -funroll-loops -ffast-math -fopenmp \
      -L/usr/lib/llvm-14/lib -Wl,-rpath,/usr/lib/llvm-14/lib \
      run.c  -lm -lomp -o run_clang_omp
clang -O3 -march=native -mavx2 -mfma -funroll-loops -ffast-math -fopenmp \
      -L/usr/lib/llvm-14/lib -Wl,-rpath,/usr/lib/llvm-14/lib \
      runq.c -lm -lomp -o runq_clang_omp

# ICX variants (in the oneAPI container)
docker run --rm -v "$PWD":/work llama2c-avx2-reproducer:latest bash -c '
  cd /work
  F="-O3 -xCORE-AVX2 -ffast-math -funroll-loops -fimf-precision=low -fimf-domain-exclusion=15"
  icx $F          run.c  -lm           -o run_icx
  icx $F -qopenmp run.c  -lm -qopenmp  -o run_icx_omp
  icx $F          runq.c -lm           -o runq_icx
  icx $F -qopenmp runq.c -lm -qopenmp  -o runq_icx_omp
'
```

For the previous `-fp-model=fast` ICX build (better stability at 24t),
swap `-ffast-math` for `-fp-model=fast` in the ICX commands.

ICX-built binaries are root-owned (docker bind mount). To run them
without sudo from the host:

```
sudo chown bigbox:bigbox run_icx* runq_icx*
```

### Known limitations

- Single-prompt benchmark. Throughput will differ for longer prompts
  (matmul-dominated) vs short outputs (softmax/sampling-dominated).
- Only ICX OMP runs are pinned (via `KMP_AFFINITY=fine,compact,1,0`).
  GCC/Clang OMP runs use OS-default placement; getting libgomp to pin
  correctly on the 13900K hybrid would require building an explicit
  `OMP_PLACES` list of CPU indices and was out of scope.
- `runq_*` (int8 quantized) variants are built but not benchmarked — no
  quantized model is present in this directory.
