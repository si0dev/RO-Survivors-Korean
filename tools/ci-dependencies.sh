#!/usr/bin/env bash
# Public, credential-free dependency payloads. Only the publisher writes releases.
set -euo pipefail
tag=ci-dependencies
mode=$1
kind=$2
root="$RUNNER_TEMP/ro-ci-dependencies"
mkdir -p "$root"
source /etc/os-release
test "$ID" = ubuntu && test "$VERSION_ID" = 24.04 && test "$(uname -m)" = x86_64
repo="$GITHUB_REPOSITORY"
baseline=$(sed -n 's/^google-colab-cli==//p' tools/llm/colab-requirements.txt)
[[ "$baseline" =~ ^[0-9]+\.[0-9]+\.[0-9]+$ ]]
platform=ubuntu24-x64-v1
list_assets() {
  gh api "repos/$repo/releases/tags/$tag" --jq '.assets[] | select(.state=="uploaded") | .name' 2>/dev/null || true
}
version="$baseline"
if [[ "$kind" == python ]]; then
  test "$(python -c 'import sys; print(f"{sys.version_info.major}.{sys.version_info.minor}")')" = 3.12
  name="python-$platform-py312-$version.tar.gz"
elif [[ "$kind" == browser ]]; then
  name="browser-$platform-node22-playwright1.56.1.tar.gz"
  test "$(node -p 'process.versions.node.split(".")[0]')" = 22
elif [[ "$kind" == rclone ]]; then
  name="rclone-$platform-1.70.3.tar.gz"
else
  exit 2
fi
work=$(mktemp -d "$root/work.XXXXXX")
trap 'rm -rf "$work"' EXIT
payload="$work/payload"
archive="$work/$name"
mkdir -p "$payload"
download() {
  local digest
  digest=$(gh api "repos/$repo/releases/tags/$tag" --jq ".assets[] | select(.name==\"$name\" and .state==\"uploaded\") | .digest" 2>/dev/null) || return 1
  [[ "$digest" =~ ^sha256:[a-f0-9]{64}$ ]] || return 1
  gh release download "$tag" --repo "$repo" --pattern "$name" --dir "$work" >/dev/null || return 1
  printf '%s  %s\n' "$(cut -d: -f2 <<< "$digest")" "$archive" | sha256sum -c - || return 1
  tar -xzf "$archive" -C "$payload" || return 1
}
build() (
  # Do not expose the publishing token to npm/pip or other package code.
  unset GH_TOKEN GITHUB_TOKEN COLAB_ADC_JSON COLAB_ADC_JSON_V2 COLAB_ADC_JSON_V3 RCLONE_CONFIG_SECRET
  case "$kind" in
    python)
      python -m pip install --disable-pip-version-check --target "$payload/packages" "google-colab-cli==$version" requests
      python -m pip freeze --path "$payload/packages" > "$payload/requirements.lock"
      # Console-script shebangs can point to the builder's Python installation.
      rm -rf "$payload/packages/bin"
      find "$payload/packages" -type d -name __pycache__ -prune -exec rm -rf {} +
      ;;
    browser)
      npm install --prefix "$payload" --no-save --package-lock=false playwright@1.56.1
      PLAYWRIGHT_BROWSERS_PATH="$payload/browsers" "$payload/node_modules/.bin/playwright" install chromium
      # The browser installer records its original client path; consumers supply their own.
      rm -rf "$payload/browsers/.links"
      ;;
    rclone)
      local zip=rclone-v1.70.3-linux-amd64.zip
      curl -fsSL --retry 2 "https://downloads.rclone.org/v1.70.3/SHA256SUMS" -o "$payload/SHA256SUMS"
      curl -fsSL --retry 2 "https://downloads.rclone.org/v1.70.3/$zip" -o "$payload/$zip"
      (cd "$payload"; grep -E '[[:space:]]\*?rclone-v1\.70\.3-linux-amd64\.zip$' SHA256SUMS | sha256sum -c -)
      unzip -q "$payload/$zip" -d "$work/unzip"
      cp "$work/unzip/rclone-v1.70.3-linux-amd64/rclone" "$payload/rclone"
      ;;
  esac
)
validate() (
  unset GH_TOKEN GITHUB_TOKEN COLAB_ADC_JSON COLAB_ADC_JSON_V2 COLAB_ADC_JSON_V3 RCLONE_CONFIG_SECRET
  case "$kind" in
    python)
      PYTHONPATH="$payload/packages" python - "$version" <<'PY' || return 1
import sys, importlib.metadata as m
from colab_cli.auth import AuthProvider
from colab_cli.common import state
import requests
assert m.version("google-colab-cli") == sys.argv[1]
assert any(e.name == "colab" for e in m.entry_points(group="console_scripts"))
PY
      PYTHONPATH="$payload/packages" python -m pip check
      ;;
    browser)
      test "$(node -p "require('$payload/node_modules/playwright/package.json').version")" = 1.56.1 || return 1
      local code="const {chromium}=require('$payload/node_modules/playwright'); (async()=>{const b=await chromium.launch({headless:true}); await b.close()})().catch(e=>{console.error(e.message);process.exit(1)})"
      if ! PLAYWRIGHT_BROWSERS_PATH="$payload/browsers" node -e "$code"; then
        "$payload/node_modules/.bin/playwright" install-deps chromium || return 1
        PLAYWRIGHT_BROWSERS_PATH="$payload/browsers" node -e "$code"
      fi
      ;;
    rclone)
      (cd "$payload"; grep -E '[[:space:]]\*?rclone-v1\.70\.3-linux-amd64\.zip$' SHA256SUMS | sha256sum -c -) || return 1
      unzip -p "$payload/rclone-v1.70.3-linux-amd64.zip" rclone-v1.70.3-linux-amd64/rclone | cmp - "$payload/rclone" || return 1
      "$payload/rclone" version | grep -Fx 'rclone v1.70.3'
      ;;
  esac
)
if [[ "$mode" == restore ]]; then
  if download && validate; then
    echo "Dependency release hit: $name"
  else
    if [[ "${RO_CI_REQUIRE_RELEASE:-0}" == 1 ]]; then
      echo "RELEASE_RESTORE_FAILED=$name"
      exit 1
    fi
    echo "Dependency release unavailable or invalid; using upstream pinned bootstrap"
    rm -rf "$payload"; mkdir -p "$payload"
    build
    validate
  fi
  dest="$root/$kind"
  rm -rf "$dest"
  mv "$payload" "$dest"
  case "$kind" in
    python)
      mkdir -p "$dest/bin"
      cat > "$dest/bin/colab" <<'SH'
#!/usr/bin/env bash
exec python -c 'from importlib.metadata import entry_points; import sys; sys.exit(next(e for e in entry_points(group="console_scripts") if e.name=="colab").load()())' "$@"
SH
      chmod +x "$dest/bin/colab"
      printf 'PYTHONPATH=%s\n' "$dest/packages" >> "$GITHUB_ENV"
      printf '%s\n' "$dest/bin" >> "$GITHUB_PATH"
      ;;
    browser)
      test ! -e node_modules || { echo "Refusing to replace existing node_modules"; exit 1; }
      ln -s "$dest/node_modules" node_modules
      printf 'PLAYWRIGHT_BROWSERS_PATH=%s\n' "$dest/browsers" >> "$GITHUB_ENV"
      ;;
    rclone)
      mkdir -p "$HOME/.cache/ro-llm/rclone"
      cp "$dest/"{SHA256SUMS,rclone-v1.70.3-linux-amd64.zip} "$HOME/.cache/ro-llm/rclone/"
      printf '%s\n' "$dest" >> "$GITHUB_PATH"
      ;;
  esac
  exit 0
fi
[[ "$mode" == publish ]] || exit 2
test "$GITHUB_REF" = refs/heads/main
# Assets are immutable: never overwrite or remove the last known-good payload.
if list_assets | grep -Fx "$name" >/dev/null; then echo "Already published: $name"; exit 0; fi
build
validate
tar -czf "$archive" -C "$payload" .
if ! gh release view "$tag" --repo "$repo" >/dev/null 2>&1; then
  gh release create "$tag" --repo "$repo" --target "$GITHUB_SHA" --prerelease --latest=false --title "CI dependencies (internal automation)" --notes "Public upstream software for automated CI. Not a Korean patch download. Versioned, immutable dependency bundles; no credentials."
fi
test "$(gh release view "$tag" --repo "$repo" --json isPrerelease --jq .isPrerelease)" = true
gh release upload "$tag" "$archive" --repo "$repo"
# Verify that the actual uploaded asset has the same GitHub-side digest.
expected="sha256:$(sha256sum "$archive" | cut -d ' ' -f1)"
actual=$(gh api "repos/$repo/releases/tags/$tag" --jq ".assets[] | select(.name==\"$name\" and .state==\"uploaded\") | .digest")
test "$expected" = "$actual"
echo "Published and verified: $name"
