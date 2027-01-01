#!/bin/bash
set -euo pipefail
cd "$(dirname "$0")/Source"
exec bash build.sh
