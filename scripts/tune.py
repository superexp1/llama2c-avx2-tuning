"""
Optuna-driven search over ICX compile flags + libiomp5 runtime env for
llama2.c run.c on a 13900K. Objective = median tok/s across N runs of
the same seed/prompt/n_tokens.

Run from this dir:
    python tune.py --trials 60 --runs-per-trial 3 --target-threads 24

Each trial:
  1. Sample a set of compile flags.
  2. Build ./run_tuned in the oneAPI container, keyed by flag hash (cached).
  3. Sample a set of runtime env vars.
  4. Run ./run_tuned in the container with that env, RUNS_PER_TRIAL times.
  5. Return the median tok/s. Higher = better.

Optuna stores trials in optuna.db (sqlite) so you can resume and view in
optuna-dashboard.
"""

import argparse
import hashlib
import json
import os
import shlex
import statistics
import subprocess
import sys
import time
from pathlib import Path

import optuna

# Paths come from env so this works in any layout. See scripts/setup.sh.
LLAMA_DIR  = Path(os.environ.get("LLAMA2C_SRC",
                  Path(__file__).resolve().parent.parent / "llama2.c"))
MODEL_HOST = Path(os.environ.get("LLAMA2C_MODEL",
                  LLAMA_DIR / "stories15M.bin"))
TUNE_DIR   = Path(__file__).resolve().parent
BIN_CACHE  = Path(os.environ.get("BIN_CACHE", TUNE_DIR / "bin_cache"))
BIN_CACHE.mkdir(parents=True, exist_ok=True)
DB_PATH = TUNE_DIR / "optuna.db"
LOG_PATH = TUNE_DIR / "trials.jsonl"

IMAGE = os.environ.get("REPRODUCER_IMAGE", "llama2c-avx2-reproducer:latest")
SEED = 42
PROMPT = "Once upon a time in a quiet forest"
N_TOKENS = 256


def flag_hash(flags: list[str]) -> str:
    h = hashlib.sha256(" ".join(flags).encode()).hexdigest()[:12]
    return h


def build_binary(compile_flags: list[str]) -> Path:
    """Build run.c with given flags inside the container. Cached by flag hash."""
    h = flag_hash(compile_flags)
    out = BIN_CACHE / f"run_{h}"
    if out.exists():
        return out

    cmd = [
        "docker", "run", "--rm",
        "-v", f"{LLAMA_DIR}:/work",
        "-v", f"{BIN_CACHE}:/out",
        IMAGE, "bash", "-c",
        f"cd /work && icx {' '.join(shlex.quote(f) for f in compile_flags)} "
        f"run.c -lm -qopenmp -o /out/run_{h}"
    ]
    r = subprocess.run(cmd, capture_output=True, text=True, timeout=120)
    if r.returncode != 0:
        # Save error for debugging; raise to make Optuna mark trial as failed
        (BIN_CACHE / f"run_{h}.err").write_text(r.stderr)
        raise RuntimeError(f"build failed (hash={h}): {r.stderr[-500:]}")
    return out


def run_bench(bin_path: Path, env: dict, runs: int) -> tuple[float, list[float]]:
    """Run the binary N times, return (median_tps, samples)."""
    samples = []
    base_env = []
    for k, v in env.items():
        base_env += ["-e", f"{k}={v}"]

    for _ in range(runs):
        cmd = [
            "docker", "run", "--rm",
            "-v", f"{LLAMA_DIR}:/work",
            "-v", f"{BIN_CACHE}:/cache",
            "-v", f"{MODEL_HOST.parent}:/data",
            *base_env,
            IMAGE, "bash", "-c",
            f"cd /work && /cache/{bin_path.name} /data/{MODEL_HOST.name} "
            f"-s {SEED} -n {N_TOKENS} -i {shlex.quote(PROMPT)} 2>&1 | "
            f"grep 'achieved tok/s' | awk '{{print $NF}}'"
        ]
        r = subprocess.run(cmd, capture_output=True, text=True, timeout=180)
        out = r.stdout.strip()
        if not out:
            raise RuntimeError(f"no tok/s in output; stderr={r.stderr[-300:]}")
        samples.append(float(out))
    return statistics.median(samples), samples


def objective(trial: optuna.Trial, runs_per_trial: int, target_threads: int) -> float:
    # ---- compile-time search space ----
    fp_model = trial.suggest_categorical(
        "fp_model", ["-ffast-math", "-fp-model=fast", "-fp-model=precise"]
    )
    unroll_thr = trial.suggest_categorical("unroll_threshold", [150, 300, 500, 1000])
    inline_thr = trial.suggest_categorical("inline_threshold", [225, 500, 1000])
    vec_interleave = trial.suggest_categorical("vec_interleave", [1, 2, 4])
    imf_precision = trial.suggest_categorical("imf_precision", ["low", "medium", "high"])
    imf_domain = trial.suggest_categorical("imf_domain_exclusion", [0, 3, 7, 15])
    funroll = trial.suggest_categorical("funroll_loops", [True, False])
    flto = trial.suggest_categorical("flto", [True, False])
    zmm_usage = trial.suggest_categorical("zmm_usage", ["low", "high"])

    compile_flags = [
        "-O3", "-xCORE-AVX2",
        fp_model,
        f"-fimf-precision={imf_precision}",
        f"-fimf-domain-exclusion={imf_domain}",
        f"-mllvm", f"-unroll-threshold={unroll_thr}",
        f"-mllvm", f"-inline-threshold={inline_thr}",
        f"-mllvm", f"-force-vector-interleave={vec_interleave}",
        f"-qopt-zmm-usage={zmm_usage}",
    ]
    if funroll:
        compile_flags.append("-funroll-loops")
    if flto:
        compile_flags.append("-flto")

    # ---- runtime env search space ----
    kmp_aff = trial.suggest_categorical("kmp_affinity", [
        "none",
        "granularity=fine,compact,1,0",
        "granularity=fine,scatter",
        "granularity=fine,compact",
        "granularity=thread,compact,1,0",
    ])
    kmp_blocktime = trial.suggest_categorical("kmp_blocktime", [0, 1, 10, 100, 200])
    omp_dynamic = trial.suggest_categorical("omp_dynamic", ["true", "false"])
    omp_wait_policy = trial.suggest_categorical("omp_wait_policy", ["active", "passive"])

    env = {
        "OMP_NUM_THREADS": str(target_threads),
        "KMP_BLOCKTIME": str(kmp_blocktime),
        "OMP_DYNAMIC": omp_dynamic,
        "OMP_WAIT_POLICY": omp_wait_policy,
    }
    if kmp_aff != "none":
        env["KMP_AFFINITY"] = kmp_aff

    # ---- build + run ----
    t0 = time.time()
    try:
        bin_path = build_binary(compile_flags)
    except RuntimeError as e:
        trial.set_user_attr("build_error", str(e)[:300])
        raise optuna.TrialPruned()  # mark as pruned, not failed (it's a code issue, not infeasible)
    build_s = time.time() - t0

    t0 = time.time()
    median_tps, samples = run_bench(bin_path, env, runs_per_trial)
    run_s = time.time() - t0

    # Log full trial
    rec = {
        "trial": trial.number,
        "median_tps": median_tps,
        "samples": samples,
        "build_s": build_s,
        "run_s": run_s,
        "compile_flags": compile_flags,
        "env": env,
    }
    with LOG_PATH.open("a") as f:
        f.write(json.dumps(rec) + "\n")

    trial.set_user_attr("samples", samples)
    trial.set_user_attr("build_s", build_s)
    trial.set_user_attr("run_s", run_s)
    return median_tps


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--trials", type=int, default=60)
    ap.add_argument("--runs-per-trial", type=int, default=3)
    ap.add_argument("--target-threads", type=int, default=24)
    ap.add_argument("--study", default="llama2c_avx2")
    args = ap.parse_args()

    if not MODEL_HOST.exists():
        print(f"ERROR: model not found at {MODEL_HOST}", file=sys.stderr)
        sys.exit(1)

    storage = f"sqlite:///{DB_PATH}"
    study = optuna.create_study(
        study_name=args.study,
        storage=storage,
        direction="maximize",
        load_if_exists=True,
        sampler=optuna.samplers.TPESampler(seed=0, n_startup_trials=10),
    )

    print(f"Study: {args.study}  trials={args.trials}  runs/trial={args.runs_per_trial}  threads={args.target_threads}")
    print(f"DB:    {DB_PATH}")
    print(f"Log:   {LOG_PATH}")
    print()

    study.optimize(
        lambda t: objective(t, args.runs_per_trial, args.target_threads),
        n_trials=args.trials,
        show_progress_bar=False,
    )

    print()
    print(f"=== best trial: {study.best_trial.number} ===")
    print(f"median tok/s: {study.best_value:.2f}")
    print("params:")
    for k, v in study.best_trial.params.items():
        print(f"  {k:24s} {v}")
    print(f"samples: {study.best_trial.user_attrs.get('samples')}")


if __name__ == "__main__":
    main()
