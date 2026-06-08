# Compiler & build variables that affect AVX2 throughput

A reference checklist of every knob that meaningfully changed (or could
change) the llama2.c benchmark numbers in this directory. Grouped by
category, with per-compiler notes for GCC 13.3, Clang 20.1, and ICX 2026.

Each entry says what it does, what the legal values are, which compilers
honor it, and the typical magnitude of effect on throughput (rough orders).

---

## 1. Optimization level

| Flag | Effect | GCC | Clang | ICX |
|---|---|:---:|:---:|:---:|
| `-O0` | No optimization. Reference for "what the C says". | ✓ | ✓ | ✓ |
| `-O1` | Basic opts, no vectorization. | ✓ | ✓ | ✓ |
| `-O2` | Most opts, no aggressive vectorization on GCC. | ✓ | ✓ | ✓ |
| `-O3` | Vectorize + unroll + inline aggressively. **Our baseline.** | ✓ | ✓ | ✓ |
| `-Ofast` | `-O3 + -ffast-math` (and a few more). | ✓ | ✓ | ✓ |
| `-Os` | Size-optimized. Disables vectorization width. | ✓ | ✓ | ✓ |
| `-Oz` | More size-aggressive than -Os. | ✗ | ✓ | ✓ |
| `-Og` | Debug-friendly opts. | ✓ | ✓ | ✓ |

**Magnitude**: O0 → O3 is typically **5–20×** for math-heavy code.

---

## 2. Floating-point model

| Flag | Effect | GCC | Clang | ICX |
|---|---|:---:|:---:|:---:|
| `-ffast-math` | Enables fast `expf`/`tanhf` routing (libmvec/SVML), reassociation, FMA fusion, finite-math-only, no errno. | ✓ | ✓ | ✓ |
| `-fno-math-errno` | Skip setting `errno` from math fns. Needed for vectorization. | ✓ | ✓ | ✓ |
| `-funsafe-math-optimizations` | Allow reordering/identity transforms. | ✓ | ✓ | ✓ |
| `-ffinite-math-only` | Assume no NaN/Inf. | ✓ | ✓ | ✓ |
| `-fno-signed-zeros` | Treat -0.0 == +0.0. | ✓ | ✓ | ✓ |
| `-fassociative-math` | Reorder fp additions/multiplies. | ✓ | ✓ | ✓ |
| `-freciprocal-math` | Replace `a/b` with `a * (1/b)`. | ✓ | ✓ | ✓ |
| `-fno-trapping-math` | No fp exceptions. | ✓ | ✓ | ✓ |
| `-fp-model=precise\|fast\|consistent\|strict` | ICX shorthand for combinations. `fast` ≈ partial `-ffast-math` w/o aggressive reassoc. | ✗ | ✗ | ✓ |
| `-fimf-precision=high\|medium\|low` | SVML precision dial. `low` is fastest. | ✗ | ✗ | ✓ |
| `-fimf-domain-exclusion=N` | Bitmask of which corner cases SVML may skip handling. `15` = skip NaN+Inf+denormal+zero. | ✗ | ✗ | ✓ |
| `-fimf-arch-consistency=true` | Force same fp results across CPUs (slower). | ✗ | ✗ | ✓ |
| `-fexcess-precision=fast\|standard` | Where to use higher internal precision. | ✓ | ✓ | ✓ |
| `-fsingle-precision-constant` | Treat literals like `1.0` as float not double. | ✓ | ✗ | ✗ |
| `-mfpmath=sse\|387\|both` | Which FP unit to target. | ✓ | ✗ | ✗ |

**Magnitude observed in this bench**: adding `-ffast-math` was **1.2–2.7×**
on GCC/Clang (libmvec activation), near no-op on ICX (`-fp-model=fast`
already routed SVML).

---

## 3. ISA / target

| Flag | Effect | GCC | Clang | ICX |
|---|---|:---:|:---:|:---:|
| `-march=native` | Detect host CPU and enable all its extensions. | ✓ | ✓ | ✓ |
| `-march=skylake-avx512` / `-march=haswell` / etc. | Pin to a specific micro-arch. | ✓ | ✓ | ✓ |
| `-mtune=native` / `-mtune=<cpu>` | Tune scheduling for a CPU without enabling new ISA. | ✓ | ✓ | ✓ |
| `-mavx2 -mfma` | Enable AVX2 + FMA explicitly. | ✓ | ✓ | ✓ |
| `-mavx512f -mavx512dq -mavx512bw -mavx512vl` | Enable AVX-512 (not usable on 13900K — fused off). | ✓ | ✓ | ✓ |
| `-mavx512vnni -mavx512vpopcntdq` | AVX-512 sub-extensions. | ✓ | ✓ | ✓ |
| `-mprefer-vector-width=128\|256\|512` | Cap auto-vec width. | ✓ | ✓ | ✓ |
| `-xCORE-AVX2` | Intel shorthand: AVX2 + FMA + BMI. | ✗ | ✗ | ✓ |
| `-xCOMMON-AVX512` / `-xSKYLAKE-AVX512` / `-xICELAKE-SERVER` / `-xSAPPHIRERAPIDS` | Intel ISA presets. | ✗ | ✗ | ✓ |
| `-xHost` | ICX equivalent of `-march=native`. | ✗ | ✗ | ✓ |
| `-ax<isa>` | Build multi-versioned code with runtime dispatch. | ✗ | ✗ | ✓ |
| `-qopt-zmm-usage=high\|low` | ICX: prefer 512-bit zmm vs 256-bit ymm. | ✗ | ✗ | ✓ |

**13900K constraint**: AVX-512 is fused off. Adding `-mavx512f` will fault
at runtime. We use AVX2+FMA only.

---

## 4. Vectorization

| Flag | Effect | GCC | Clang | ICX |
|---|---|:---:|:---:|:---:|
| `-ftree-vectorize` (GCC) / `-fvectorize` (Clang/ICX) | Enable loop vectorizer. Default at -O3. | ✓ | ✓ | ✓ |
| `-fslp-vectorize` | Straight-line / superword vectorization. | ✓ | ✓ | ✓ |
| `-mllvm -force-vector-width=N` | Force vec width regardless of cost model. | ✗ | ✓ | ✓ |
| `-mllvm -force-vector-interleave=N` | Force interleave factor. | ✗ | ✓ | ✓ |
| `-mllvm -vectorize-loops=true\|false` | Hard on/off. | ✗ | ✓ | ✓ |
| `-mllvm -vectorizer-min-trip-count=N` | Don't vectorize loops with fewer iterations than N. | ✗ | ✓ | ✓ |
| `-fopenmp-simd` | Enable `#pragma omp simd` only, no runtime. | ✓ | ✓ | ✓ |
| `-fno-vectorize` | Disable. | ✗ | ✓ | ✓ |
| `-vec-threshold=N` (Intel classic) / cost-model knobs | Lower threshold = vectorize even unprofitable loops. | ✗ | ✗ | (legacy icc only) |

**Note**: `-mllvm` flags need exact LLVM version match to internal LLVM
options. Clang 20 and ICX 2026 may accept different names.

---

## 5. Unrolling

| Flag | Effect | GCC | Clang | ICX |
|---|---|:---:|:---:|:---:|
| `-funroll-loops` | Unroll loops with known trip counts. | ✓ | ✓ | ✓ |
| `-funroll-all-loops` | Unroll even with unknown trip counts (risky). | ✓ | ✗ | ✗ |
| `-fpartial-unroll` | Partial unroll. | ✓ | ✓ | ✓ |
| `-mllvm -unroll-threshold=N` | Body-size threshold above which not to unroll. | ✗ | ✓ | ✓ |
| `-mllvm -unroll-count=N` | Force a specific factor. | ✗ | ✓ | ✓ |
| `-mllvm -unroll-runtime` | Generate runtime trip-count peeling. | ✗ | ✓ | ✓ |
| `--param max-unroll-times=N` | GCC: cap unroll factor. | ✓ | ✗ | ✗ |
| `--param max-unrolled-insns=N` | GCC: cap unroll body size. | ✓ | ✗ | ✗ |

---

## 6. Inlining

| Flag | Effect | GCC | Clang | ICX |
|---|---|:---:|:---:|:---:|
| `-finline-functions` | Inline small functions. | ✓ | ✓ | ✓ |
| `-finline-functions-called-once` | Inline single-use functions. | ✓ | ✓ | ✓ |
| `-fno-inline` | Disable inlining. | ✓ | ✓ | ✓ |
| `-finline-limit=N` | GCC: pseudo-budget. | ✓ | ✗ | ✗ |
| `--param inline-unit-growth=N` | GCC: % growth allowed across TU. | ✓ | ✗ | ✗ |
| `--param early-inlining-insns=N` | GCC: early-inliner budget. | ✓ | ✗ | ✗ |
| `-mllvm -inline-threshold=N` | Clang/ICX: cost-model threshold. | ✗ | ✓ | ✓ |
| `-mllvm -inlinehint-threshold=N` | Threshold for functions marked `inline`. | ✗ | ✓ | ✓ |
| `-mllvm -inlinecold-threshold=N` | Threshold for cold paths. | ✗ | ✓ | ✓ |
| `-finline-max-total-size=N` / `-finline-max-size=N` | ICX: caps. | ✗ | ✗ | ✓ |
| `-finline-hint-functions` | Force inline of `__attribute__((always_inline))`. | ✓ | ✓ | ✓ |

---

## 7. Link-time / interprocedural optimization

| Flag | Effect | GCC | Clang | ICX |
|---|---|:---:|:---:|:---:|
| `-flto` | Link-time optimization. | ✓ | ✓ | ✓ |
| `-flto=thin` | LLVM ThinLTO (parallel, faster than full LTO). | ✗ | ✓ | ✓ |
| `-flto=full` | LLVM full LTO. | ✗ | ✓ | ✓ |
| `-flto=auto` / `-flto=N` | GCC: jobs parameter. | ✓ | ✗ | ✗ |
| `-ipo` (Intel classic) | Cross-TU inlining at link. | ✗ | ✗ | (legacy icc, `-flto` for icx) |
| `-fwhole-program` | GCC: treat all TUs as one program. | ✓ | ✗ | ✗ |
| `-fno-semantic-interposition` | Allow inlining across translation units in shared libs. **Big effect.** | ✓ | ✓ | ✓ |
| `-fvisibility=hidden` | Hide non-explicit symbols → enables more inlining. | ✓ | ✓ | ✓ |

**Magnitude**: LTO is typically **1.05–1.15×** for `run.c` (single TU
program — limited gain). Larger for multi-TU codebases.

---

## 8. Profile-guided optimization (PGO)

| Flag | Effect | GCC | Clang | ICX |
|---|---|:---:|:---:|:---:|
| `-fprofile-generate[=dir]` | Step 1: instrument for collection. | ✓ | ✓ | ✓ |
| `-fprofile-use[=dir]` | Step 2: use the gathered profiles. | ✓ | ✓ | ✓ |
| `-fprofile-instr-generate` / `-fprofile-instr-use` | Clang sample profile variant. | ✗ | ✓ | ✓ |
| `-fcs-profile-generate` | GCC context-sensitive PGO. | ✓ | ✗ | ✗ |
| `-prof-gen` / `-prof-use` (Intel classic) | Legacy icc syntax. | ✗ | ✗ | (legacy) |
| `-fauto-profile` | GCC/Clang: AutoFDO from perf samples. | ✓ | ✓ | ✗ |

**Magnitude**: PGO typically adds **1.10–1.25×** beyond `-O3`. Untried in this bench.

---

## 9. Loop transformations

| Flag | Effect | GCC | Clang | ICX |
|---|---|:---:|:---:|:---:|
| `-ftree-loop-distribution` | Split mixed loops by dependence. | ✓ | ✓ (via -O3) | ✓ |
| `-ftree-loop-distribute-patterns` | Detect memset/memcpy idioms. | ✓ | ✓ | ✓ |
| `-ftree-loop-vectorize` | Loop-level vectorization. | ✓ | (default) | ✓ |
| `-ftree-slp-vectorize` | SLP vectorization. | ✓ | (default) | ✓ |
| `-funswitch-loops` | Pull invariant conditionals out of loops. | ✓ | ✓ | ✓ |
| `-fsplit-loops` | Split loops to remove a condition. | ✓ | ✗ | ✗ |
| `-fpeel-loops` | Peel first/last iterations. | ✓ | ✓ | ✓ |
| `-floop-interchange` | Swap nested loops for better access pattern. | ✓ | ✗ | ✓ |
| `-floop-block` / `-floop-strip-mine` / `-floop-parallelize-all` | GRAPHITE polyhedral. | ✓ | ✗ | ✗ |
| `-floop-unroll-and-jam` | Outer unroll + fuse. | ✓ | ✗ | ✓ |
| `-fpredictive-commoning` | Move loop-carried values to registers. | ✓ | ✓ | ✓ |
| `-fmodulo-sched` | Software pipelining. | ✓ | ✗ | ✓ |
| `-qopt-prefetch=0..5` | ICX: prefetch aggressiveness. | ✗ | ✗ | ✓ |
| `-qopt-mem-layout-trans=0..4` | ICX: array-of-struct → struct-of-array. | ✗ | ✗ | ✓ |

---

## 10. Code layout & linkage

| Flag | Effect | GCC | Clang | ICX |
|---|---|:---:|:---:|:---:|
| `-fPIC` / `-fPIE` | Position-independent. | ✓ | ✓ | ✓ |
| `-fno-plt` | Avoid PLT trampolines for calls. | ✓ | ✓ | ✓ |
| `-fno-semantic-interposition` | Big inlining win for shared libs. | ✓ | ✓ | ✓ |
| `-fdata-sections -ffunction-sections` | One section per symbol → `-Wl,--gc-sections` strips dead. | ✓ | ✓ | ✓ |
| `-falign-functions=N` / `-falign-loops=N` | Align hot starts. | ✓ | ✓ | ✓ |
| `-fno-omit-frame-pointer` | Keep `%rbp` for profiling. Costs ~1 reg. | ✓ | ✓ | ✓ |
| `-fno-asynchronous-unwind-tables` | Drop `.eh_frame`. | ✓ | ✓ | ✓ |
| `-mcmodel=small\|medium\|large` | Limits on text+data size. | ✓ | ✓ | ✓ |
| `-static-intel` | Bundle Intel libs (libimf, libsvml, libiomp5) statically. | ✗ | ✗ | ✓ |
| `-fuse-ld=lld\|gold\|bfd\|mold` | Pick linker. | ✓ | ✓ | ✓ |

---

## 11. OpenMP / threading

| Flag | Effect | GCC | Clang | ICX |
|---|---|:---:|:---:|:---:|
| `-fopenmp` | Enable OpenMP. GCC → libgomp. Clang → libomp (LLVM). | ✓ | ✓ | ✓ |
| `-qopenmp` | ICX preferred spelling. Links libiomp5 (Intel). | ✗ | ✗ | ✓ |
| `-fopenmp-simd` | Pragmas only, no runtime. | ✓ | ✓ | ✓ |
| `-fopenmp-targets=<list>` | GPU/offload targets. | ✓ | ✓ | ✓ |
| `-pthread` | Link pthread (required for OMP). | ✓ | ✓ | ✓ |

### The three OMP runtimes (verified by `ldd` on this dir's binaries)

| Binary | Runtime | Library | Env vars honored |
|---|---|---|---|
| `run_gcc_omp` | **GNU libgomp** | `/lib/x86_64-linux-gnu/libgomp.so.1` | `OMP_*`, `GOMP_*`. **Ignores `KMP_*`.** |
| `run_clang_omp` | **LLVM libomp 14** | `/usr/lib/llvm-14/lib/libomp.so.5` | `OMP_*`, `KMP_*` (syntax), but pinning **doesn't actually help** on 13900K hybrid (verified: regressed 608 → 437 at 24t with `KMP_AFFINITY=fine,compact,1,0`). |
| `run_icx_omp` | **Intel libiomp5 2026** | `/opt/intel/oneapi/compiler/2026.0/lib/libiomp5.so` | `OMP_*`, `KMP_*`. **`KMP_AFFINITY=fine,compact,1,0` recovered 24t from 876 → 1368 tok/s.** |

libgomp and libomp/libiomp5 are completely separate codebases. libomp
(LLVM) was forked from libiomp5 ~2013 and has drifted since. The runtime
the OS resolves at load time is determined entirely by `-fopenmp` /
`-qopenmp` and which compiler did the linking — they cannot be mixed in
the same process safely.

---

## 12. Vector math library routing

| Library | Compiler default | How to force |
|---|---|---|
| libmvec (glibc) | GCC, Clang at `-O3 -ffast-math` only | `-ffast-math` |
| libm (scalar) | Everyone otherwise | (no flag) |
| SVML (Intel) | ICX always at `-O3` (any `-fp-model=fast` or `-ffast-math`) | -fimf-precision=, -fimf-domain-exclusion= |
| Sleef | Manual link | `-lsleef`, plus call `Sleef_*` directly |
| Mass (IBM XL) | Power-only | n/a |
| Vector Mass (Cray) | Cray-only | n/a |

**This was the single biggest factor in this bench.** libmvec being
gated behind `-ffast-math` was hiding 1.6–2.5× of GCC/Clang performance.

---

## 13. Memory model & safety (codegen impact)

| Flag | Effect | GCC | Clang | ICX |
|---|---|:---:|:---:|:---:|
| `-fstack-protector` / `-fstack-protector-strong` / `-fstack-protector-all` | Add canary checks. | ✓ | ✓ | ✓ |
| `-fno-stack-protector` | Remove for speed. | ✓ | ✓ | ✓ |
| `-fstack-clash-protection` | Probe each page on growth. | ✓ | ✓ | ✓ |
| `-fcf-protection=full\|branch\|return` | Intel CET (CPU-level CFI). | ✓ | ✓ | ✓ |
| `-D_FORTIFY_SOURCE=0\|1\|2\|3` | Compile-time + libc-runtime buffer checks. | ✓ | ✓ | ✓ |
| `-fno-trapv` / `-ftrapv` | Trap on signed overflow. | ✓ | ✓ | ✓ |
| `-fwrapv` / `-fno-wrapv` | Assume signed overflow wraps. | ✓ | ✓ | ✓ |
| `-fno-strict-aliasing` | Allow pointer-type-punning. | ✓ | ✓ | ✓ |
| `-fno-strict-overflow` | Don't assume signed never overflows. | ✓ | ✓ | ✓ |

---

## 14. Sanitizers (drastic codegen change)

| Flag | Effect | GCC | Clang | ICX |
|---|---|:---:|:---:|:---:|
| `-fsanitize=address` | ASan: heap/stack/global OOB, UAF. | ✓ | ✓ | ✓ |
| `-fsanitize=thread` | TSan: data races. | ✓ | ✓ | ✓ |
| `-fsanitize=undefined` | UBSan: signed overflow, oob shift, etc. | ✓ | ✓ | ✓ |
| `-fsanitize=memory` | MSan: uninitialized reads. | ✗ | ✓ | ✓ |
| `-fsanitize=leak` | LSan only. | ✓ | ✓ | ✓ |
| `-fsanitize=cfi` | Control-flow integrity (requires LTO). | ✗ | ✓ | ✓ |
| `-fsanitize=kernel-address` | KASAN-style. | ✓ | ✓ | ✗ |
| `-fno-omit-frame-pointer` | Needed for sane backtraces. | ✓ | ✓ | ✓ |

**Magnitude**: sanitizers are typically **2–10× slowdown**; never use for
perf benchmarking.

---

## 15. Diagnostic / introspection (no codegen change)

| Flag | Effect | GCC | Clang | ICX |
|---|---|:---:|:---:|:---:|
| `-Rpass=loop-vectorize` | LLVM: report vectorized loops. | ✗ | ✓ | ✓ |
| `-Rpass-missed=loop-vectorize` | Report skipped loops + why. | ✗ | ✓ | ✓ |
| `-Rpass-analysis=loop-vectorize` | Cost analysis. | ✗ | ✓ | ✓ |
| `-fopt-info-vec` / `-fopt-info-loop` / `-fopt-info-all` | GCC: report optimizations. | ✓ | ✗ | ✗ |
| `-qopt-report=N -qopt-report-phase=vec,loop` | ICX: per-fn .optrpt files. | ✗ | ✗ | ✓ |
| `-save-temps` | Keep .i, .s, .o intermediates. | ✓ | ✓ | ✓ |
| `-### -v` | Show driver commands without running them. | ✓ | ✓ | ✓ |

---

## 16. C / C++ standard & semantics

| Flag | Effect | GCC | Clang | ICX |
|---|---|:---:|:---:|:---:|
| `-std=c89\|c99\|c11\|c17\|c23\|gnu99\|...` | C dialect. | ✓ | ✓ | ✓ |
| `-std=c++14\|c++17\|c++20\|c++23` | C++ dialect. | ✓ | ✓ | ✓ |
| `-fexceptions` / `-fno-exceptions` | C++ exceptions (also affects C codegen slightly). | ✓ | ✓ | ✓ |
| `-frtti` / `-fno-rtti` | C++ RTTI. | ✓ | ✓ | ✓ |
| `-fpermissive` | Allow some non-conforming code. | ✓ | ✓ | ✓ |
| `-fno-builtin` | Don't recognize C standard library names as builtins. | ✓ | ✓ | ✓ |

---

## 17. Compile-time environment variables

| Variable | Effect |
|---|---|
| `CC` | C compiler invocation (used by `make`, `./configure`). |
| `CXX` | C++ compiler. |
| `CPP` | Preprocessor only. |
| `LD` | Linker. |
| `AR` | Static-lib archiver. |
| `CFLAGS` | C compiler flags. |
| `CXXFLAGS` | C++ compiler flags. |
| `CPPFLAGS` | Preprocessor flags (`-D…`, `-I…`). |
| `LDFLAGS` | Linker flags. |
| `LDLIBS` / `LIBS` | Libraries to link. |
| `CPATH` / `C_INCLUDE_PATH` / `CPLUS_INCLUDE_PATH` | Extra include search paths. |
| `LIBRARY_PATH` | Extra link search paths at compile time. |
| `LD_LIBRARY_PATH` | Extra search paths at runtime. |
| `LD_RUN_PATH` | Becomes rpath at link. |
| `PATH` | Determines which `gcc`/`clang`/`icx` is found. |
| `MAKEFLAGS` / `MAKE_J` | Parallelism for make. |
| `TMPDIR` | Where the compiler spills temporaries. |

---

## 18. Runtime environment (OpenMP / threading)

### Generic OpenMP (all runtimes)

| Variable | Effect |
|---|---|
| `OMP_NUM_THREADS=N` | Thread count. |
| `OMP_PROC_BIND=close\|spread\|master\|true\|false` | Whether to pin & how. |
| `OMP_PLACES=cores\|threads\|sockets\|<list>` | Where to pin. |
| `OMP_DYNAMIC=true\|false` | Allow runtime to adjust thread count. |
| `OMP_SCHEDULE=static\|dynamic\|guided\|auto[,chunk]` | Default schedule policy. |
| `OMP_WAIT_POLICY=active\|passive` | Spin or block when idle. |
| `OMP_STACKSIZE=...M` | Per-thread stack. |
| `OMP_MAX_ACTIVE_LEVELS=N` | Max nesting. |
| `OMP_THREAD_LIMIT=N` | Global cap. |
| `OMP_DISPLAY_ENV=true` | Print all values at startup. |

### Intel-specific (libiomp5, used by ICX)

| Variable | Effect |
|---|---|
| `KMP_AFFINITY=granularity=X,Y,Z` | Intel's pinning syntax (more granular than OMP_PLACES). **Recovered ICX 24t in this bench.** |
| `KMP_HW_SUBSET=NcMt` | Force N cores × M threads/core. |
| `KMP_BLOCKTIME=N` | ms to spin before blocking (default 200ms). Lower = better for short bursty work. |
| `KMP_LIBRARY=throughput\|turnaround\|serial` | Throughput=spin, Turnaround=block fast. |
| `KMP_HOT_TEAMS_MODE=0\|1` | Pre-allocate hot teams. |
| `KMP_SETTINGS=1` | Print OMP env at startup. |
| `KMP_AFFINITY_RESPECT=0` | Don't respect OS affinity mask. |
| `KMP_TASKING=on\|off` | Task scheduler on/off. |
| `MKL_NUM_THREADS=N` | MKL specifically (when ICX code calls MKL). |

### GCC-specific (libgomp)

| Variable | Effect |
|---|---|
| `GOMP_CPU_AFFINITY="0-23"` | Pin list. Note: not equivalent to KMP_AFFINITY — regressed GCC at 24t in this bench. |
| `GOMP_STACKSIZE=N` | Per-thread stack. |
| `GOMP_SPINCOUNT=N` | Spin iterations before block. |
| `GOMP_DEBUG=1` | Trace decisions. |

### Clang-specific (libomp = LLVM OpenMP, fork of libiomp5)

Honors `KMP_*` syntax since libomp originated as a fork of libiomp5.
**Empirically**, on this 13900K hybrid CPU, `KMP_AFFINITY=fine,compact,1,0`
*regressed* `run_clang_omp` at 24 threads (608 → 437 tok/s). LLVM libomp
14 (Ubuntu 24.04's version) has older hybrid-scheduling logic than
Intel's libiomp5 2026. Either upgrade libomp to a newer LLVM, or leave
Clang/libomp at default placement on this hardware.

---

## 19. Runtime environment (allocator & memory)

| Variable | Effect |
|---|---|
| `MALLOC_ARENA_MAX=N` | glibc malloc arenas (default 8 × cores). Lower = less RSS, more contention. |
| `LD_PRELOAD=/path/to/libmimalloc.so` (or jemalloc, tcmalloc) | Swap in faster allocator. |
| `MIMALLOC_LARGE_OS_PAGES=1` / `MIMALLOC_RESERVE_HUGE_OS_PAGES=N` | 2 MB / 1 GB pages. |
| `MIMALLOC_VERBOSE=1` / `MIMALLOC_SHOW_STATS=1` | Diagnostics. |
| `MALLOC_CONF=...` | jemalloc tuning. |
| `LD_PRELOAD=/lib/x86_64-linux-gnu/libhugetlbfs.so` | huge pages for malloc. |
| THP via `/sys/kernel/mm/transparent_hugepage/enabled` | always/madvise/never. Big effect on large-model loads. |

---

## 20. Runtime environment (CPU / system)

| Variable / setting | Effect |
|---|---|
| `numactl --cpunodebind=0 --membind=0 ./bin` | Pin to NUMA node. Not relevant on single-socket 13900K. |
| `numactl -C 0-15 ./bin` | Pin to logical CPUs. **Equivalent to P-core-only on 13900K.** |
| `taskset -c 0-15 ./bin` | Same idea, simpler interface. |
| `setarch -R ./bin` | Disable ASLR. Reduces variance for benchmarks. |
| `chrt -f 99 ./bin` | SCHED_FIFO realtime priority. Removes preemption from variance. |
| `nice -n -20 ./bin` | Conventional priority bump. |
| `cpupower frequency-set -g performance` | Lock turbo / disable frequency scaling. |
| `intel_pstate=passive` boot flag | Hand frequency back to cpufreq governors. |
| `echo 0 > /proc/sys/kernel/randomize_va_space` | Disable ASLR globally (needs root). |
| Hyperthreading on/off in BIOS | Swaps 8P+SMT for 8P-only — different OMP scaling story. |

---

## 21. Linker flags (codegen-adjacent)

| Flag | Effect |
|---|---|
| `-Wl,-O1` / `-Wl,-O2` | Linker optimizes string tables, hash chains. Tiny effect. |
| `-Wl,--gc-sections` | Remove unreferenced sections. |
| `-Wl,--as-needed` | Drop libraries with no used symbols. |
| `-Wl,-z,now` | Resolve all symbols at load (vs lazy PLT). |
| `-Wl,-z,relro` | Read-only relocations. |
| `-Wl,--icf=safe\|all` | Identical Code Folding (lld/gold). |
| `-Wl,-rpath,<dir>` | Embed library search path. Used for `run_clang_omp` → llvm-14 libomp. |
| `-static` | Fully static binary. |
| `-static-libgcc` / `-static-libstdc++` | Static C/C++ runtimes only. |
| `-Wl,--strip-all` / `-s` | Strip symbols. |

---

## 22. Source-level pragmas / attributes (per-function knobs)

| Construct | Effect | GCC | Clang | ICX |
|---|---|:---:|:---:|:---:|
| `#pragma omp simd` | Vectorize this loop. | ✓ | ✓ | ✓ |
| `#pragma GCC ivdep` / `#pragma ivdep` / `#pragma clang loop ivdep(enable)` | Ignore vector-dep. | ✓ | ✓ | ✓ |
| `#pragma clang loop unroll_count(N)` | Per-loop unroll. | ✗ | ✓ | ✓ |
| `#pragma clang loop vectorize_width(N)` | Force width. | ✗ | ✓ | ✓ |
| `#pragma GCC optimize(...)` | Per-fn optimization. | ✓ | ✗ | ✗ |
| `__attribute__((always_inline))` | Force inline. | ✓ | ✓ | ✓ |
| `__attribute__((noinline))` | Never inline. | ✓ | ✓ | ✓ |
| `__attribute__((hot))` / `cold` | Branch-prediction hint. | ✓ | ✓ | ✓ |
| `__attribute__((target("avx2,fma")))` | Per-function ISA. | ✓ | ✓ | ✓ |
| `__attribute__((target_clones("default,avx2,avx512f")))` | Multi-versioned dispatch. | ✓ | ✓ | ✓ |
| `__restrict__` / `restrict` | No-alias pointer. **Often unlocks vectorization.** | ✓ | ✓ | ✓ |
| `__builtin_assume_aligned(p, N)` | Tell compiler `p` is N-byte aligned. | ✓ | ✓ | ✓ |
| `__builtin_expect(x, c)` | Branch hint. | ✓ | ✓ | ✓ |

---

## Quick "knobs that paid off in this bench"

In order of impact:

1. **`-ffast-math` on GCC/Clang** → 1.6–2.7× single-thread. Activates libmvec vector math routing. The single biggest config-level lever in this bench.
2. **`KMP_AFFINITY=granularity=fine,compact,1,0` for ICX/libiomp5** → fixed 876 → 1368 tok/s 24t regression. Does **not** help libomp (Clang) or libgomp (GCC) — runtime-specific.
3. **Switching GCC → ICX** at matched flag intent → 1.2–1.5× across all thread counts. Combines SVML vs libmvec gap + libiomp5 vs libgomp barrier-cost gap.
4. **`-march=native -mavx2 -mfma`** → required floor; without `-mavx2` GCC stays at SSE4.
5. **`-funroll-loops`** → ~5% on `matmul`.
6. **`-fimf-precision=low -fimf-domain-exclusion=15`** for ICX → ~5% on softmax/`expf` (SVML picks faster impls).
7. **`-fp-model=fast` for ICX** → already on at `-O3`. Worth setting explicitly; **gave better 24t stability than `-ffast-math`** (1208 tight vs 1368 with wider spread).

## Knobs that didn't help (in this bench)

- `-flto` on `run.c` — single TU, no inter-procedural gain.
- `-mllvm -force-vector-width=4 -mllvm -force-vector-interleave=4 -mllvm -unroll-threshold=300` for ICX — code is already vector-dense via hand-rolled intrinsics; forcing wider widths produced spills.
- `OMP_WAIT_POLICY=active` for ICX at 24t — active spin hurt under hybrid scheduling.
- `GOMP_CPU_AFFINITY=0-23` for GCC at 24t — regressed 666 → 193 tok/s. libgomp interprets the pin list differently than libiomp5's `KMP_AFFINITY`.
- `KMP_AFFINITY=fine,compact,1,0` for **Clang/libomp 14** — regressed 608 → 437 at 24t. The flag is recognized but libomp 14's hybrid-scheduling logic differs from libiomp5 2026.
- `KMP_AFFINITY=granularity=core,compact` — collapsed throughput to 265 tok/s (over-aggressive packing).
- `KMP_HW_SUBSET=8c,2t` — equivalent to 16 threads, slower than 24 with affinity.
- `OMP_PROC_BIND=close OMP_PLACES=cores` for libgomp at 16t — modest help, not enough to recover the dip.

## Knobs not tried that might help

- **PGO** (`-fprofile-generate` / `-fprofile-use`) — likely 1.10–1.20× over -O3 for inner-loop branches in `sampler`.
- **AutoFDO** with perf-collected profiles — similar magnitude, easier to apply (no train/eval split).
- **Source-level `__restrict__`** on `matmul` pointer args — would let GCC/Clang vectorize the inner loop without `-ffast-math`. ICX already uses `restrict` semantics implicitly under `-ffast-math`.
- **`-falign-loops=32`** — small but consistent on Skylake-derived cores.
- **Mimalloc/jemalloc via `LD_PRELOAD`** — would help only at model load time, not steady-state inference.
- **Transparent huge pages** — 58 MB model would fit in 30× 2 MB pages, fewer TLB misses. Set `/sys/kernel/mm/transparent_hugepage/enabled` to `always`.
- **`-static-intel`** — would let ICX binaries run on the host without docker. Adds ~6 MB to each binary but removes the GLIBC_2.38 runtime constraint.
- **`numactl -C 0-15` to pin to P-cores only** — would force ICX to use only 16 logical CPUs. Might match 24t throughput more deterministically without needing `KMP_AFFINITY`.
- **Newer LLVM libomp** (15+) — Ubuntu 24.04 ships libomp from llvm-14 (2022 release). LLVM 18+ libomp has better hybrid-CPU scheduling. Would likely make Clang/libomp also benefit from `KMP_AFFINITY`.
- **`OMP_PLACES="{0:2:1},{2:2:1},{4:2:1},{6:2:1},{8:2:1},{10:2:1},{12:2:1},{14:2:1}"`** — explicit per-core place list for libgomp. Tedious to construct but would give libgomp the same packing libiomp5 gets from `KMP_AFFINITY=compact,1,0`.
