#!/usr/bin/env bash
set -euo pipefail
mkdir -p /logs/verifier
/opt/sdb-verifier/bin/sdb-verify \
  --submission-dir /workspace \
  --reference /tests/reference/target.wav \
  --output-dir /logs/verifier \
  --task-meta /tests/task_meta.json
