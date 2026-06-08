#!/usr/bin/env bash
# scripts/setup.sh — fetch the artifacts this repo tunes but does NOT redistribute.
#
# Clones Andrej Karpathy's llama2.c source and downloads the stories15M
# fp32 checkpoint into ./llama2.c/. Exports LLAMA2C_SRC and LLAMA2C_MODEL
# for the other scripts.
#
# Usage:
#     bash scripts/setup.sh
#
# Idempotent — safe to re-run.
set -euo pipefail

REPO_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
LLAMA_SRC="${LLAMA2C_SRC:-${REPO_ROOT}/llama2.c}"
MODEL_URL="${LLAMA2C_MODEL_URL:-https://huggingface.co/karpathy/tinyllamas/resolve/main/stories15M.bin}"

if [[ ! -d "${LLAMA_SRC}" ]]; then
  echo "==> Cloning karpathy/llama2.c into ${LLAMA_SRC}"
  git clone --depth 1 https://github.com/karpathy/llama2.c.git "${LLAMA_SRC}"
else
  echo "==> ${LLAMA_SRC} already exists, skipping clone"
fi

MODEL_PATH="${LLAMA_SRC}/stories15M.bin"
if [[ ! -f "${MODEL_PATH}" ]]; then
  echo "==> Fetching stories15M.bin (≈58 MB) to ${MODEL_PATH}"
  curl -sSL --fail -o "${MODEL_PATH}" "${MODEL_URL}"
else
  echo "==> ${MODEL_PATH} already present, skipping download"
fi

echo
echo "Setup complete. Export these into your shell to use the other scripts:"
echo "  export LLAMA2C_SRC=${LLAMA_SRC}"
echo "  export LLAMA2C_MODEL=${MODEL_PATH}"
