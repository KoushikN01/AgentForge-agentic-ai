#!/usr/bin/env bash
# Run from the repo root with bash scripts/codespaces.sh setup|check|run
set -euo pipefail
cd "$(dirname "$0")/.."
if [[ ${1:-} == setup ]]; then
    python3 -m venv .venv
    .venv/bin/python -m pip install --upgrade pip
    .venv/bin/python -m pip install torch --index-url https://download.pytorch.org/whl/cpu
    .venv/bin/python -m pip install -e '.[dev]'
    npm --prefix frontend ci
    exit
fi
if [[ ! -x .venv/bin/python ]]; then
    echo "First run bash scripts/codespaces.sh setup" >&2
    exit 1
fi
source .venv/bin/activate
case "${1:-}" in
    check)
        unset OPENAI_API_KEY AMD_API_KEY
        python -m pytest -v backend/tests/test_api_incidents.py backend/tests/test_db_repository.py \
            -k 'sequential_order or setup_failure or batch_skips or stale_claim'
        ;;
    run)
        if [[ -z ${AMD_API_KEY:-} ]]; then
            echo "Set AMD_API_KEY as a Codespaces secret and restart, or use check." >&2
            exit 1
        fi
        export OPENAI_API_KEY="$AMD_API_KEY"
        export OPENAI_BASE_URL=https://api.tokenlab.amd.com/v1
        python -m uvicorn app.main:app --host 127.0.0.1 --port 8000 &
        api=$!
        trap 'kill "$api" 2>/dev/null || true' EXIT
        until curl -fsS http://127.0.0.1:8000/health >/dev/null 2>&1; do
            kill -0 "$api" 2>/dev/null || { wait "$api"; exit 1; }
            sleep 1
        done
        unset AMD_API_KEY OPENAI_API_KEY
        if [[ ${CODESPACES:-} == true ]]; then
            export VITE_API_BASE_URL=/api
        fi
        npm --prefix frontend run dev -- --host 127.0.0.1 --strictPort
        ;;
    *) echo "Choose setup, check or run" >&2; exit 2 ;;
esac
