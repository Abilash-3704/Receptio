#!/usr/bin/env bash
# Fetch CareCall-Bench (pinned) and its data into .benchmarks/, with its own environment. Free: no
# model is called. Needs git and uv. About 600 MB.
set -euo pipefail
root="$(cd "$(dirname "$0")/../.." && pwd)"
dir="${CARECALL_DIR:-$root/.benchmarks/carecall-bench}"
carecall=6d1c640
tau2=989d3285ae669e49503324bdb9981bf14fccedeb

if [ ! -d "$dir/.git" ]; then
  git clone https://github.com/surgy-health/carecall-bench "$dir"
fi
git -C "$dir" checkout -q "$carecall"
data="$dir/third_party/tau2-bench"
if [ ! -d "$data/.git" ]; then
  mkdir -p "$dir/third_party"
  git clone --no-checkout --filter=blob:none https://github.com/sierra-research/tau2-bench "$data"
  git -C "$data" sparse-checkout set --no-cone '/data/tau2/' '!/data/tau2/results/'
fi
git -C "$data" checkout -q "$tau2"
cd "$dir"
uv sync --frozen --extra dev
# What Receptio's own modules import. --python: otherwise an activated environment gets them.
uv pip install -q --python .venv/bin/python pydantic-settings==2.14.1 sqlalchemy==2.0.49
echo "Ready. Next: benchmarks/carecall/bench --guards off --sample 3 --max-usd 1"
