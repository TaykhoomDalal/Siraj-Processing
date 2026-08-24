#!/usr/bin/env bash
set -euo pipefail

root="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
name="siraj-processing"
locked=false
name_set=false
mamba_command="${MAMBA_EXE:-mamba}"

usage() {
  cat <<'EOF'
Usage: scripts/create_environment.sh [--locked] [--name NAME | NAME]

Without --locked, create or update from environment.yml. With --locked, use
the audited Linux explicit lock. The default environment is siraj-processing.
EOF
}

while (($#)); do
  case "$1" in
    --locked)
      locked=true
      shift
      ;;
    --name)
      if (($# < 2)); then
        echo "missing value for --name" >&2
        usage >&2
        exit 2
      fi
      if $name_set; then
        echo "only one environment name may be supplied" >&2
        exit 2
      fi
      name="$2"
      name_set=true
      shift 2
      ;;
    -h|--help)
      usage
      exit 0
      ;;
    -*)
      echo "unknown option: $1" >&2
      usage >&2
      exit 2
      ;;
    *)
      if $name_set; then
        echo "only one environment name may be supplied" >&2
        exit 2
      fi
      name="$1"
      name_set=true
      shift
      ;;
  esac
done

if [[ ! "$name" =~ ^[A-Za-z0-9][A-Za-z0-9._-]*$ ]]; then
  echo "environment name must start with a letter or number and contain only letters, numbers, '.', '_', or '-'" >&2
  exit 2
fi
if ! command -v "$mamba_command" >/dev/null 2>&1; then
  echo "mamba is required to create the processing environment" >&2
  exit 1
fi

environment_exists() {
  "$mamba_command" env list |
    awk -v target="$name" '
      $1 == target { found = 1 }
      END { exit(found ? 0 : 1) }
    '
}

validate_environment() {
  "$mamba_command" run --name "$name" python -c \
    'import sys; sys.path.insert(0, sys.argv[1]); from siraj_processing import validate_runtime_lock; validate_runtime_lock()' \
    "$root/scripts"
}

if $locked; then
  specification="$root/environment-lock-linux-64.txt"
  [[ -f "$specification" ]] || {
    echo "missing Linux environment lock: $specification" >&2
    exit 1
  }
  platform="$(
    "$mamba_command" info --json |
      python -c 'import json, sys; print(json.load(sys.stdin)["platform"])'
  )"
  if [[ "$platform" != "linux-64" ]]; then
    echo "--locked requires linux-64, found $platform" >&2
    exit 1
  fi
  if environment_exists; then
    "$mamba_command" install \
      --name "$name" \
      --file "$specification" \
      --yes
  else
    "$mamba_command" create \
      --name "$name" \
      --file "$specification" \
      --yes
  fi
else
  specification="$root/environment.yml"
  if environment_exists; then
    "$mamba_command" env update \
      --name "$name" \
      --file "$specification" \
      --prune \
      --yes
  else
    "$mamba_command" env create \
      --name "$name" \
      --file "$specification" \
      --yes
  fi
fi

validate_environment
echo "validated Mamba environment '$name' from $(basename "$specification")"
