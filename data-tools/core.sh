#!/usr/bin/env bash
# Run in an empty temporary workspace, with an absolute path to a verified extract.
set -euo pipefail
source_dir=$(cd "$(dirname "$0")/.." && pwd)
test ! -e pack
test -f "$1"
test "$2" != ""
export LC_ALL=C.UTF-8 PYTHONHASHSEED=0 OPENBLAS_NUM_THREADS=1
mkdir -p pack
printf '%s\n' "$2" > pack/date
python3 "$source_dir/index_map.py" "$1" pack/map.db
python3 "$source_dir/overview.py" pack/map.db
python3 "$source_dir/coast.py" pack/map.db
python3 "$source_dir/data-tools/extract.py" "$1"
