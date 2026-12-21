#!/usr/bin/env bash
# 运行测试案例校验（CI 调用）：bash scripts/run_cases.sh --replay
set -euo pipefail
cd "$(dirname "$0")/.."
exec python -m wishboard case validate --dir cases "$@"