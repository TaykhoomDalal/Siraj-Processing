#!/usr/bin/env bash
set -euo pipefail

root="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
environment_name="${SIRAJ_PROCESSING_ENVIRONMENT:-siraj-processing}"
mamba_command="${MAMBA_EXE:-mamba}"
download_args=()
mode="full"
mode_flag=""
for argument in "$@"; do
  case "$argument" in
    --full)
      if [[ -n "$mode_flag" ]]; then
        echo "choose only one of --full or --curated-only" >&2
        exit 2
      fi
      mode="full"
      mode_flag="--full"
      ;;
    --curated-only)
      if [[ -n "$mode_flag" ]]; then
        echo "choose only one of --full or --curated-only" >&2
        exit 2
      fi
      mode="curated"
      mode_flag="--curated-only"
      ;;
    *)
      download_args+=("$argument")
      ;;
  esac
done

if ! command -v "$mamba_command" >/dev/null 2>&1; then
  echo "mamba is required; run scripts/create_environment.sh first" >&2
  exit 1
fi
if ! "$mamba_command" env list |
  awk -v target="$environment_name" '
    $1 == target { found = 1 }
    END { exit(found ? 0 : 1) }
  '
then
  echo "missing Mamba environment: $environment_name" >&2
  echo "run: bash scripts/create_environment.sh $environment_name" >&2
  exit 1
fi

process_args=("--full")
verify_args=()
if [[ "$mode" == "curated" ]]; then
  process_args=()
  verify_args=("--curated-only")
fi

"$mamba_command" run --name "$environment_name" \
  python "$root/scripts/download_data.py" "${download_args[@]}"
if [[ "$mode" == "curated" ]]; then
  rm -f \
    "$root"/MPRA/mpra-*-full.parquet \
    "$root"/Variant-Pairs/variant-pairs-*-full.parquet \
    "$root"/Saturation-Mutagenesis/saturation-*-full.parquet
fi
"$mamba_command" run --name "$environment_name" \
  python "$root/scripts/process.py" "${process_args[@]}"
"$mamba_command" run --name "$environment_name" \
  python "$root/scripts/verify_outputs.py" "${verify_args[@]}"
