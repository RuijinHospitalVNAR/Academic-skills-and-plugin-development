#!/usr/bin/env bash
set -euo pipefail
PLUGIN_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
exec bash "$PLUGIN_DIR/../install.sh" "${1:-list}" academic-writing "${@:2}"
