#!/usr/bin/env bash
# Exercise actual git ref updates against an isolated bare repository.
set -euo pipefail
tmp=$(mktemp -d)
trap 'rm -rf "$tmp"' EXIT
git init -q --bare --initial-branch=main "$tmp/origin"
git clone -q "$tmp/origin" "$tmp/a"
git -C "$tmp/a" config user.name test
git -C "$tmp/a" config user.email test@example.invalid
git -C "$tmp/a" commit -qm base --allow-empty
git -C "$tmp/a" push -q origin main
base=$(git -C "$tmp/a" rev-parse HEAD)
git -C "$tmp/a" commit -qm reviewed --allow-empty
candidate=$(git -C "$tmp/a" rev-parse HEAD)
git -C "$tmp/a" push -q origin "$candidate:refs/heads/main"
test "$(git --git-dir="$tmp/origin" rev-parse main)" = "$candidate"
git -C "$tmp/a" commit -qm another-reviewed --allow-empty
stale=$(git -C "$tmp/a" rev-parse HEAD)
git -C "$tmp/a" switch -q --detach "$candidate"
git -C "$tmp/a" commit -qm concurrent-manual --allow-empty
manual=$(git -C "$tmp/a" rev-parse HEAD)
git -C "$tmp/a" push -q origin "$manual:refs/heads/main"
if git -C "$tmp/a" push origin "$stale:refs/heads/main" >/dev/null 2>&1; then
  echo "Stale reviewed commit incorrectly overwrote main" >&2
  exit 1
fi
test "$(git --git-dir="$tmp/origin" rev-parse main)" = "$manual"
test "$(git -C "$tmp/a" rev-parse "$candidate^")" = "$base"
echo "REVIEWED_FAST_FORWARD_RACE_PASS"
