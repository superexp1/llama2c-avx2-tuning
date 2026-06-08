"""
Round-3 narrow sweep — fix architectural knobs at round-2 best, sweep only
runtime OMP details, validate each trial with 10 runs.

Search space (5 knobs only):
  - threads      {20, 22, 24}
  - kmp_library  {throughput, turnaround}
  - kmp_hot_teams_mode {0, 1}
  - kmp_hot_teams_max_level {1, 2}
  - omp_schedule {static, dynamic,8, guided, auto}
  - kmp_blocktime {1, 10, 100, 200}

= 3 × 2 × 2 × 2 × 4 × 4 = 384 combinations. With 60 trials TPE will hit ~15% of grid.

Runs the round-2 PGO binary by default.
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
DB_PATH = TUNE_DIR / "optuna3.db"
LOG_PATH = TUNE_DIR / "trials3.jsonl"

IMAGE = os.environ.get("REPRODUCER_IMAGE", "llama2c-avx2-reproducer:latest")
SEED = 42
PROMPT = "Once upon a time in a quiet forest"
N_TOKENS = 256

# Use the PGO binary built by scripts/build_pgo.sh — round-2 flags + profile-use
BINARY = os.environ.get("BINARY", "run_icx_pgo")


def run_bench(env: dict, runs: int) -> tuple[float, list[float]]:
    samples = []
    base_env = []
    for k, v in env.items():
        base_env += ["-e", f"{k}={v}"]
    for _ in range(runs):
        cmd = [
            "docker", "run", "--rm",
            "-v", f"{LLAMA_DIR}:/work",
            "-v", f"{MODEL_HOST.parent}:/data",
            *base_env,
            IMAGE, "bash", "-c",
            f"cd /work && ./{BINARY} /data/{MODEL_HOST.name} "
            f"-s {SEED} -n {N_TOKENS} -i {shlex.quote(PROMPT)} 2>&1 | "
            f"grep 'achieved tok/s' | awk '{{print $NF}}'"
        ]
        r = subprocess.run(cmd, capture_output=True, text=True, timeout=120)
        out = r.stdout.strip()
        if not out:
            raise RuntimeError(f"no tok/s; stderr={r.stderr[-300:]}")
        samples.append(float(out))
    return statistics.median(samples), samples


def objective(trial: optuna.Trial, runs_per_trial: int) -> float:
    threads = trial.suggest_categorical("threads", [20, 22, 24])
    kmp_library = trial.suggest_categorical("kmp_library", ["throughput", "turnaround"])
    kmp_hot_teams_mode = trial.suggest_categorical("kmp_hot_teams_mode", [0, 1])
    kmp_hot_teams_max_level = trial.suggest_categorical("kmp_hot_teams_max_level", [1, 2])
    omp_schedule = trial.suggest_categorical("omp_schedule", ["static", "dynamic,8", "guided", "auto"])
    kmp_blocktime = trial.suggest_categorical("kmp_blocktime", [1, 10, 100, 200])

    env = {
        "OMP_NUM_THREADS": str(threads),
        "KMP_AFFINITY": "granularity=thread,compact,1,0",
        "KMP_BLOCKTIME": str(kmp_blocktime),
        "KMP_LIBRARY": kmp_library,
        "KMP_HOT_TEAMS_MODE": str(kmp_hot_teams_mode),
        "KMP_HOT_TEAMS_MAX_LEVEL": str(kmp_hot_teams_max_level),
        "OMP_SCHEDULE": omp_schedule,
        "OMP_DYNAMIC": "false",
        "OMP_WAIT_POLICY": "passive",
    }

    t0 = time.time()
    median_tps, samples = run_bench(env, runs_per_trial)
    run_s = time.time() - t0

    rec = {"trial": trial.number, "median_tps": median_tps, "samples": samples,
           "run_s": run_s, "env": env}
    with LOG_PATH.open("a") as f:
        f.write(json.dumps(rec) + "\n")

    trial.set_user_attr("samples", samples)
    trial.set_user_attr("min", min(samples))
    trial.set_user_attr("max", max(samples))
    return median_tps


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--trials", type=int, default=40)
    ap.add_argument("--runs-per-trial", type=int, default=10)
    ap.add_argument("--study", default="llama2c_avx2_v3_pgo")
    args = ap.parse_args()

    if not MODEL_HOST.exists():
        print(f"ERROR: model not found at {MODEL_HOST}", file=sys.stderr); sys.exit(1)

    storage = f"sqlite:///{DB_PATH}"
    study = optuna.create_study(
        study_name=args.study, storage=storage, direction="maximize",
        load_if_exists=True,
        sampler=optuna.samplers.TPESampler(seed=0, n_startup_trials=10),
    )
    print(f"Study: {args.study}  trials={args.trials}  runs/trial={args.runs_per_trial}")
    study.optimize(
        lambda t: objective(t, args.runs_per_trial),
        n_trials=args.trials, show_progress_bar=False,
    )
    print()
    print(f"=== best trial: {study.best_trial.number} ===")
    print(f"median tok/s: {study.best_value:.2f}  min: {study.best_trial.user_attrs.get('min'):.1f}  max: {study.best_trial.user_attrs.get('max'):.1f}")
    print("params:")
    for k, v in study.best_trial.params.items():
        print(f"  {k:24s} {v}")


if __name__ == "__main__":
    main()
