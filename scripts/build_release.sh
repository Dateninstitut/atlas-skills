#!/bin/sh
# Builds the release files from the committed tree. Nothing is uploaded. Changed from TGDC's scripts/build_release.sh.
#   dist/atlas-data-card-v<version>.tar.gz    git archive of skills/atlas-data-card under the prefix atlas-data-card/
#   dist/SHA256SUMS                           its checksum
set -eu

cd "$(git rev-parse --show-toplevel)"
skill=skills/atlas-data-card
version=$(sed -n 's/^  version: "\(.*\)"$/\1/p' "$skill/SKILL.md")
if [ -n "$(git status --porcelain -- "$skill")" ]; then
  echo "Uncommitted changes in $skill. Commit them first: the archive is built from HEAD." >&2
  exit 1
fi
name="atlas-data-card-v$version.tar.gz"
mkdir -p dist
# Every entry is stamped with the commit time (--mtime needs Git 2.38 or newer) and gzip -n omits its own timestamp,
# so the same commit gives the same bytes.
stamp=$(git log -1 --format=%cI HEAD)
git -c core.autocrlf=false archive --format=tar --mtime="$stamp" --prefix=atlas-data-card/ "HEAD:$skill" | gzip -n -9 > "dist/$name"
cd dist
if command -v shasum >/dev/null 2>&1; then shasum -a 256 "$name" > SHA256SUMS; else sha256sum "$name" > SHA256SUMS; fi
cat SHA256SUMS
