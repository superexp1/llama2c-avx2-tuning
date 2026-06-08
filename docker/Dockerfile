# Reproducible image for llama2c-avx2-tuning.
# Derives from Intel's public oneAPI toolkit image (ICX 2026) and adds the
# system libraries needed to compile and run the bench harness.
#
# Build:
#   make image              # from the repo root, or:
#   docker build --network=host -t llama2c-avx2-reproducer:latest .
#
# `--network=host` is required because the Intel-internal apt repo enabled in
# the base image is unreachable from buildkit's default network namespace on
# some Linux hosts. With --network=host the apt step pulls from the standard
# Ubuntu mirrors instead.

FROM intel/oneapi-toolkit:latest

RUN apt-get update \
 && DEBIAN_FRONTEND=noninteractive apt-get install -y --no-install-recommends \
      zlib1g-dev \
      libsdl2-dev \
      libsdl2-ttf-dev \
      python3 python3-pip python3-venv \
      git \
 && rm -rf /var/lib/apt/lists/*

# Optuna driver dependencies (only needed if you want to re-run the sweeps;
# the bench harness itself is bash-only).
RUN python3 -m pip install --no-cache-dir --break-system-packages \
      optuna scikit-learn

WORKDIR /work
