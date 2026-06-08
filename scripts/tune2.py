"""
Round-2 Optuna sweep — expanded knob set for llama2.c run.c on ICX 2026 / 13900K.

Adds vs round 1 (tune.py):

Compile-time (new):
  - -fno-semantic-interposition (bool)
  - -falign-loops={16,32,64}
  - -falign-functions={16,32,64}
  - -mprefer-vector-width={128,256}
  - -fno-plt (bool)
  - -qopt-prefetch={0,2,4,5}              # ICX prefetch aggressiveness
  - -mllvm -slp-threshold={-7,-5,-3,-1}    # SLP vectorizer cost
  - -mtune={generic,native,alderlake}      # uarch tuning

Runtime (new):
  - OMP_NUM_THREADS={16,20,24,28,32}       # was hardcoded to 24
  - KMP_LIBRARY={throughput,turnaround,serial}
  - KMP_HOT_TEAMS_MODE={0,1}
  - KMP_HOT_TEAMS_MAX_LEVEL={1,2}
  - OMP_SCHEDULE={static,dynamic,guided,auto}

Carried over:
  fp_model, unroll_threshold, inline_threshold, vec_interleave, imf_precision,
  imf_domain_exclusion, funroll_loops, flto, zmm_usage,
  kmp_affinity, kmp_blocktime, omp_dynamic, omp_wait_policy

Run:
    python tune2.py --trials 100 --runs-per-trial 5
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
BIN_CACHE  = Path(os.environ.get("BIN_CACHE", TUNE_DIR / "bin_cache2"))
BIN_CACHE.mkdir(parents=True, exist_ok=True)
DB_PATH = TUNE_DIR / "optuna2.db"
LOG_PATH = TUNE_DIR / "trials2.jsonl"

IMAGE = os.environ.get("REPRODUCER_IMAGE", "llama2c-avx2-reproducer:latest")
SEED = 42
PROMPT = "Once upon a time in a quiet forest"
N_TOKENS = 256


def flag_hash(flags: list[str]) -> str:
    return hashlib.sha256(" ".join(flags).encode()).hexdigest()[:12]


def build_binary(compile_flags: list[str]) -> Path:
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
    r = subprocess.run(cmd, capture_output=True, text=True, timeout=180)
    if r.returncode != 0:
        (BIN_CACHE / f"run_{h}.err").write_text(r.stderr)
        raise RuntimeError(f"build failed (hash={h}): {r.stderr[-500:]}")
    return out


def run_bench(bin_path: Path, env: dict, runs: int) -> tuple[float, list[float]]:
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
            raise RuntimeError(f"no tok/s; stderr={r.stderr[-300:]}")
        samples.append(float(out))
    return statistics.median(samples), samples


def objective(trial: optuna.Trial, runs_per_trial: int) -> float:
    # ===== compile-time =====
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

    # new compile-time
    no_semantic_interp = trial.suggest_categorical("no_semantic_interp", [True, False])
    align_loops = trial.suggest_categorical("align_loops", [16, 32, 64])
    align_functions = trial.suggest_categorical("align_functions", [16, 32, 64])
    prefer_vec_width = trial.suggest_categorical("prefer_vec_width", [128, 256])
    no_plt = trial.suggest_categorical("no_plt", [True, False])
    opt_prefetch = trial.suggest_categorical("opt_prefetch", [0, 2, 4, 5])
    slp_threshold = trial.suggest_categorical("slp_threshold", [-7, -5, -3, -1])
    mtune = trial.suggest_categorical("mtune", ["generic", "native", "alderlake"])

    compile_flags = [
        "-O3", "-xCORE-AVX2",
        f"-mtune={mtune}",
        fp_model,
        f"-fimf-precision={imf_precision}",
        f"-fimf-domain-exclusion={imf_domain}",
        f"-mllvm", f"-unroll-threshold={unroll_thr}",
        f"-mllvm", f"-inline-threshold={inline_thr}",
        f"-mllvm", f"-force-vector-interleave={vec_interleave}",
        f"-mllvm", f"-slp-threshold={slp_threshold}",
        f"-qopt-zmm-usage={zmm_usage}",
        f"-qopt-prefetch={opt_prefetch}",
        f"-mprefer-vector-width={prefer_vec_width}",
        f"-falign-loops={align_loops}",
        f"-falign-functions={align_functions}",
    ]
    if funroll: compile_flags.append("-funroll-loops")
    if flto: compile_flags.append("-flto")
    if no_semantic_interp: compile_flags.append("-fno-semantic-interposition")
    if no_plt: compile_flags.append("-fno-plt")

    # ===== runtime =====
    threads = trial.suggest_categorical("threads", [16, 20, 24, 28, 32])
    kmp_aff = trial.suggest_categorical("kmp_affinity", [
        "none",
        "granularity=fine,compact,1,0",
        "granularity=fine,scatter",
        "granularity=thread,compact,1,0",
    ])
    kmp_blocktime = trial.suggest_categorical("kmp_blocktime", [1, 10, 100, 200])
    omp_dynamic = trial.suggest_categorical("omp_dynamic", ["true", "false"])
    omp_wait_policy = trial.suggest_categorical("omp_wait_policy", ["active", "passive"])

    # new runtime
    kmp_library = trial.suggest_categorical("kmp_library", ["throughput", "turnaround", "serial"])
    kmp_hot_teams = trial.suggest_categorical("kmp_hot_teams_mode", [0, 1])
    kmp_hot_teams_lvl = trial.suggest_categorical("kmp_hot_teams_max_level", [1, 2])
    omp_schedule = trial.suggest_categorical("omp_schedule", ["static", "dynamic,8", "guided", "auto"])

    env = {
        "OMP_NUM_THREADS": str(threads),
        "KMP_BLOCKTIME": str(kmp_blocktime),
        "OMP_DYNAMIC": omp_dynamic,
        "OMP_WAIT_POLICY": omp_wait_policy,
        "KMP_LIBRARY": kmp_library,
        "KMP_HOT_TEAMS_MODE": str(kmp_hot_teams),
        "KMP_HOT_TEAMS_MAX_LEVEL": str(kmp_hot_teams_lvl),
        "OMP_SCHEDULE": omp_schedule,
    }
    if kmp_aff != "none":
        env["KMP_AFFINITY"] = kmp_aff

    # ===== run =====
    t0 = time.time()
    try:
        bin_path = build_binary(compile_flags)
    except RuntimeError as e:
        trial.set_user_attr("build_error", str(e)[:300])
        raise optuna.TrialPruned()
    build_s = time.time() - t0

    t0 = time.time()
    try:
        median_tps, samples = run_bench(bin_path, env, runs_per_trial)
    except RuntimeError as e:
        trial.set_user_attr("run_error", str(e)[:300])
        raise optuna.TrialPruned()
    run_s = time.time() - t0

    rec = {
        "trial": trial.number, "median_tps": median_tps,
        "samples": samples, "build_s": build_s, "run_s": run_s,
        "compile_flags": compile_flags, "env": env,
    }
    with LOG_PATH.open("a") as f:
        f.write(json.dumps(rec) + "\n")

    trial.set_user_attr("samples", samples)
    trial.set_user_attr("build_s", build_s)
    trial.set_user_attr("run_s", run_s)
    trial.set_user_attr("threads", threads)
    return median_tps


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--trials", type=int, default=100)
    ap.add_argument("--runs-per-trial", type=int, default=5)
    ap.add_argument("--study", default="llama2c_avx2_v2")
    args = ap.parse_args()

    if not MODEL_HOST.exists():
        print(f"ERROR: model not found at {MODEL_HOST}", file=sys.stderr); sys.exit(1)

    storage = f"sqlite:///{DB_PATH}"
    study = optuna.create_study(
        study_name=args.study, storage=storage, direction="maximize",
        load_if_exists=True,
        sampler=optuna.samplers.TPESampler(seed=0, n_startup_trials=20),
    )
    print(f"Study: {args.study}  trials={args.trials}  runs/trial={args.runs_per_trial}")
    print(f"DB:    {DB_PATH}")
    study.optimize(
        lambda t: objective(t, args.runs_per_trial),
        n_trials=args.trials, show_progress_bar=False,
    )
    print()
    print(f"=== best trial: {study.best_trial.number} ===")
    print(f"median tok/s: {study.best_value:.2f}")
    print("params:")
    for k, v in study.best_trial.params.items():
        print(f"  {k:26s} {v}")
    print(f"samples: {study.best_trial.user_attrs.get('samples')}")


if __name__ == "__main__":
    main()
