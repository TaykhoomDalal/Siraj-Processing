#!/usr/bin/env bash
set -euo pipefail

root="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
download_args=()
process_args=()
for argument in "$@"; do
    if [[ "$argument" == "--full" ]]; then
        process_args+=("--full")
    else
        download_args+=("$argument")
    fi
done
python "$root/scripts/download_data.py" "${download_args[@]}"
python "$root/scripts/process.py" "${process_args[@]}"
python "$root/scripts/verify_outputs.py" "${process_args[@]}"
