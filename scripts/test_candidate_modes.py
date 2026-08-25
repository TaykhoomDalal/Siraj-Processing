#!/usr/bin/env python3
from __future__ import annotations

import os
import shutil
import subprocess
import sys
import unittest
from pathlib import Path

from common import require_candidate_mode
from siraj_processing import load_manifest
from snapshot_candidate_manifest import snapshot


ROOT = Path(__file__).resolve().parents[1]
MISSING_CANDIDATE = ROOT / ".missing-candidate-manifest.json"
WORKSPACE = ROOT / ".candidate-snapshot-tests"


class CandidateModeTests(unittest.TestCase):
    def setUp(self) -> None:
        shutil.rmtree(WORKSPACE, ignore_errors=True)
        WORKSPACE.mkdir()

    def tearDown(self) -> None:
        shutil.rmtree(WORKSPACE, ignore_errors=True)

    def test_candidate_mode_contract(self) -> None:
        for full, curated_only in ((True, False), (False, True)):
            require_candidate_mode(
                MISSING_CANDIDATE,
                full=full,
                curated_only=curated_only,
            )
        for full, curated_only in ((False, False), (True, True)):
            with self.assertRaisesRegex(
                RuntimeError,
                "requires exactly one",
            ):
                require_candidate_mode(
                    MISSING_CANDIDATE,
                    full=full,
                    curated_only=curated_only,
                )

    def test_candidate_generation_entry_points_reject_implicit_mode(
        self,
    ) -> None:
        commands = [
            [
                sys.executable,
                str(ROOT / "scripts/process.py"),
                "--candidate-manifest",
                str(MISSING_CANDIDATE),
            ],
            [
                sys.executable,
                str(ROOT / "scripts/verify_outputs.py"),
                "--candidate-manifest",
                str(MISSING_CANDIDATE),
            ],
            [
                "bash",
                str(ROOT / "scripts/run_all.sh"),
                "--candidate-manifest",
                str(MISSING_CANDIDATE),
            ],
            [
                "bash",
                str(ROOT / "scripts/run_all.sh"),
                f"--candidate-manifest={MISSING_CANDIDATE}",
            ],
        ]
        for dataset in ("MPRA", "Variant-Pairs", "Saturation-Mutagenesis"):
            commands.append(
                [
                    sys.executable,
                    str(ROOT / dataset / "process.py"),
                    "--output",
                    str(ROOT / f".candidate-mode-{dataset}"),
                    "--candidate-manifest",
                    str(MISSING_CANDIDATE),
                ]
            )
        for command in commands:
            with self.subTest(command=command[1]):
                result = subprocess.run(
                    command,
                    cwd=ROOT,
                    capture_output=True,
                    text=True,
                    timeout=30,
                )
                self.assertNotEqual(result.returncode, 0)
                self.assertIn(
                    "--candidate-manifest requires exactly one of "
                    "--full or --curated-only",
                    result.stderr,
                )

    def test_snapshot_digest_rejects_mutation_and_replacement(self) -> None:
        source = WORKSPACE / "candidate.json"
        source.write_bytes((ROOT / "manifest.json").read_bytes())
        candidate = WORKSPACE / "snapshot.json"
        digest = snapshot(source, candidate)
        self.assertEqual(candidate.stat().st_mode & 0o777, 0o400)
        load_manifest(candidate, digest)

        candidate.chmod(0o600)
        candidate.write_bytes(candidate.read_bytes() + b" ")
        with self.assertRaisesRegex(
            RuntimeError,
            "candidate manifest SHA-256 changed",
        ):
            load_manifest(candidate, digest)

        candidate.unlink()
        digest = snapshot(source, candidate)
        replacement = WORKSPACE / "replacement.json"
        replacement.write_text("{}\n", encoding="utf-8")
        os.replace(replacement, candidate)
        with self.assertRaisesRegex(
            RuntimeError,
            "candidate manifest SHA-256 changed",
        ):
            load_manifest(candidate, digest)

    def test_run_all_uses_one_digest_checked_snapshot(self) -> None:
        source = WORKSPACE / "candidate.json"
        source.write_bytes((ROOT / "manifest.json").read_bytes())
        log = WORKSPACE / "mamba.log"
        fake_mamba = WORKSPACE / "mamba"
        fake_mamba.write_text(
            """#!/usr/bin/env bash
set -euo pipefail
if [[ "$1" == "env" && "$2" == "list" ]]; then
  echo "siraj-processing /fake"
  exit 0
fi
if [[ "$1" != "run" ]]; then
  exit 90
fi
if [[ "$5" == */snapshot_candidate_manifest.py ]]; then
  exec "$4" "${@:5}"
fi
snapshot=""
digest=""
script=""
arguments=("$@")
index=0
while ((index < ${#arguments[@]})); do
  argument="${arguments[$index]}"
  case "$argument" in
    --candidate-manifest)
      ((index += 1))
      snapshot="${arguments[$index]}"
      ;;
    --candidate-manifest-sha256)
      ((index += 1))
      digest="${arguments[$index]}"
      ;;
    *.py)
      script="$argument"
      ;;
  esac
  ((index += 1))
done
observed="$(sha256sum "$snapshot" | awk '{print $1}')"
if [[ "$observed" != "$digest" ]]; then
  echo "candidate snapshot digest mismatch" >&2
  exit 42
fi
printf '%s|%s|%s\n' "$script" "$snapshot" "$digest" \
  >> "$SIRAJ_FAKE_MAMBA_LOG"
if [[ "${SIRAJ_FAKE_MUTATE_AFTER_DOWNLOAD:-0}" == "1" \
      && "$script" == */download_data.py ]]; then
  chmod u+w "$snapshot"
  printf '{}\n' > "$snapshot"
fi
""",
            encoding="utf-8",
        )
        fake_mamba.chmod(0o700)
        environment = {
            **os.environ,
            "MAMBA_EXE": str(fake_mamba),
            "SIRAJ_FAKE_MAMBA_LOG": str(log),
        }
        command = [
            "bash",
            str(ROOT / "scripts/run_all.sh"),
            "--full",
            "--candidate-manifest",
            str(source),
        ]
        subprocess.run(
            command,
            cwd=ROOT,
            env=environment,
            check=True,
            capture_output=True,
            text=True,
            timeout=30,
        )
        records = [
            line.split("|")
            for line in log.read_text(encoding="utf-8").splitlines()
        ]
        self.assertEqual(len(records), 3)
        self.assertEqual(len({record[1] for record in records}), 1)
        self.assertEqual(len({record[2] for record in records}), 1)
        self.assertFalse(Path(records[0][1]).exists())

        log.unlink()
        environment["SIRAJ_FAKE_MUTATE_AFTER_DOWNLOAD"] = "1"
        result = subprocess.run(
            command,
            cwd=ROOT,
            env=environment,
            capture_output=True,
            text=True,
            timeout=30,
        )
        self.assertEqual(result.returncode, 42)
        self.assertIn(
            "candidate snapshot digest mismatch",
            result.stderr,
        )
        mutation_records = [
            line.split("|")
            for line in log.read_text(encoding="utf-8").splitlines()
        ]
        self.assertEqual(len(mutation_records), 1)
        self.assertFalse(Path(mutation_records[0][1]).exists())


if __name__ == "__main__":
    unittest.main()
