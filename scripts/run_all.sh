#!/usr/bin/env bash
set -euo pipefail

root="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
environment_name="${SIRAJ_PROCESSING_ENVIRONMENT:-siraj-processing}"
mamba_command="${MAMBA_EXE:-mamba}"
download_args=()
mode="full"
mode_flag=""
candidate_manifest=""
while (($#)); do
  case "$1" in
    --full)
      if [[ -n "$mode_flag" ]]; then
        echo "choose only one of --full or --curated-only" >&2
        exit 2
      fi
      mode="full"
      mode_flag="--full"
      shift
      ;;
    --curated-only)
      if [[ -n "$mode_flag" ]]; then
        echo "choose only one of --full or --curated-only" >&2
        exit 2
      fi
      mode="curated"
      mode_flag="--curated-only"
      shift
      ;;
    --candidate-manifest)
      if (($# < 2)); then
        echo "--candidate-manifest requires a path" >&2
        exit 2
      fi
      candidate_manifest="$2"
      shift 2
      ;;
    --candidate-manifest=*)
      candidate_manifest="${1#*=}"
      if [[ -z "$candidate_manifest" ]]; then
        echo "--candidate-manifest requires a path" >&2
        exit 2
      fi
      shift
      ;;
    *)
      download_args+=("$1")
      shift
      ;;
  esac
done

if [[ -n "$candidate_manifest" && -z "$mode_flag" ]]; then
  echo "--candidate-manifest requires exactly one of --full or --curated-only" >&2
  exit 2
fi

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

candidate_snapshot=""
candidate_manifest_sha256=""
cleanup_candidate_snapshot() {
  if [[ -n "$candidate_snapshot" ]]; then
    rm -f -- "$candidate_snapshot"
  fi
}
trap cleanup_candidate_snapshot EXIT
if [[ -n "$candidate_manifest" ]]; then
  candidate_snapshot="$root/.siraj-candidate-snapshot-$$-${RANDOM}.json"
  candidate_manifest_sha256="$(
    "$mamba_command" run --name "$environment_name" \
      python "$root/scripts/snapshot_candidate_manifest.py" \
      --source "$candidate_manifest" \
      --output "$candidate_snapshot"
  )"
  if [[ ! "$candidate_manifest_sha256" =~ ^[0-9a-f]{64}$ ]]; then
    echo "candidate snapshot returned an invalid SHA-256" >&2
    exit 1
  fi
  candidate_manifest="$candidate_snapshot"
fi

process_args=("--full")
verify_args=()
if [[ "$mode" == "curated" ]]; then
  process_args=("--curated-only")
  verify_args=("--curated-only")
elif [[ -n "$candidate_manifest" ]]; then
  verify_args=("--full")
fi
candidate_args=()
if [[ -n "$candidate_manifest" ]]; then
  candidate_args=(
    "--candidate-manifest" "$candidate_manifest"
    "--candidate-manifest-sha256" "$candidate_manifest_sha256"
  )
fi

"$mamba_command" run --name "$environment_name" \
  python "$root/scripts/download_data.py" "${download_args[@]}" \
  "${candidate_args[@]}"
"$mamba_command" run --name "$environment_name" \
  python "$root/scripts/process.py" "${process_args[@]}" "${candidate_args[@]}"
"$mamba_command" run --name "$environment_name" \
  python "$root/scripts/verify_outputs.py" "${verify_args[@]}" \
  "${candidate_args[@]}"
