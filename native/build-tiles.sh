#!/usr/bin/env bash
# Build only the writer and its native regression tests in a fresh directory.
set -euo pipefail
export PATH=/usr/bin:/bin GIT_TERMINAL_PROMPT=0
test "$(uname -m)" = x86_64
here=$(cd "$(dirname "$0")" && pwd)
mkdir -m 700 -- "$1"
cd "$1"
patch=$here/valhalla-3.9.3-complexrestriction.patch
echo "b3d4b067b97322b80b0928c100f38da2839c6a8b4e2f8ec87a41816c65a245f4  $patch" | sha256sum -c -
via_patch=$here/valhalla-3.9.3-via-way-time.patch
echo "2cf31605c02cf10d432dc1e6aebbbd1431d3cb50889cfeb0fc21a97367ffc279  $via_patch" | sha256sum -c -
git init -q upstream
git -C upstream fetch --depth=1 --no-tags https://github.com/valhalla/valhalla.git refs/tags/3.9.3:refs/tags/3.9.3
git -C upstream checkout --quiet --detach refs/tags/3.9.3
test "$(git -C upstream rev-parse HEAD)" = 5c7f918e61306521d79cc4496d40c19c5305fa4b
git -C upstream ls-tree -r HEAD third_party | awk '$1=="160000" {print $3, $4}' > links
diff -u "$here/gitlinks.lock" links
git -C upstream -c protocol.allow=never -c protocol.https.allow=always submodule update --init --recursive --depth=1 --jobs=3
git -C upstream submodule status --recursive > revisions
awk 'substr($0,1,1)!=" " {exit 1} END {if (NR<16) exit 1}' revisions
test -z "$(git -C upstream status --porcelain --untracked-files=all)"
git -C upstream apply --check "$patch"
git -C upstream apply "$patch"
git -C upstream apply --check "$via_patch"
git -C upstream apply "$via_patch"
git -C upstream diff --check
cmake --version
g++-13 -dumpfullversion
protoc --version
cmake -S upstream -B build -G Ninja -DCMAKE_BUILD_TYPE=Release \
  -DCMAKE_C_COMPILER=gcc-13 -DCMAKE_CXX_COMPILER=g++-13 \
  -DENABLE_DATA_TOOLS=ON -DENABLE_TESTS=ON -DENABLE_PYTHON_BINDINGS=OFF \
  -DENABLE_SERVICES=OFF -DENABLE_CCACHE=OFF -DENABLE_SINGLE_FILES_WERROR=OFF \
  -DBUILD_SHARED_LIBS=OFF -DPREFER_EXTERNAL_DEPS=OFF -DFETCHCONTENT_FULLY_DISCONNECTED=ON
cmake --build build --parallel 2 --target valhalla_build_tiles complexrestriction
build/test/complexrestriction --gtest_output=xml:restrictions.xml
python3 - <<'PY'
from xml.etree import ElementTree
passed = {t.get('name') for t in ElementTree.parse('restrictions.xml').iter('testcase')
          if t.get('status') == 'run' and t.get('result') == 'completed' and not list(t.iter('failure'))}
if not {'SerializeUntimedOnDirtyStorage', 'SerializeTimedOnDirtyStorage'} <= passed:
    raise SystemExit('Missing native restriction tests')
PY
mapfile -t writers < <(find "$PWD/build" -type f -name valhalla_build_tiles -executable)
test "${#writers[@]}" = 1
sha256sum "${writers[0]}" | tee writer.sha256
printf 'WA_TILE_BUILDER=%s\nWA_TILE_BUILDER_SHA256=%s\n' "${writers[0]}" "$(cut -d' ' -f1 writer.sha256)" > builder.env
