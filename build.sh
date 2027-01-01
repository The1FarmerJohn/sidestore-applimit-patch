#!/usr/bin/env bash
# build.sh — download the current SideStore (or LiveContainer+SideStore) IPA,
# apply the app-limit patch, and drop the result in output/.
# Run it by hand whenever you want to update. Nothing runs on a schedule.
#
# Requirements on the host: bash, curl, unzip, zip, python3 (with lief+capstone).
#   pip install --user lief capstone   # or:  pip install --break-system-packages lief capstone
#
# Configure the upstream in config.env (copied from config.env.example on first run).
set -euo pipefail
cd "$(dirname "$0")"

[ -f config.env ] || cp config.env.example config.env
# shellcheck disable=SC1091
source config.env

OUT_DIR="${OUT_DIR:-output}"
WORK="$(mktemp -d)"
trap 'rm -rf "$WORK"' EXIT
mkdir -p "$OUT_DIR"

echo "==> Resolving upstream IPA"
if [ "${SOURCE:-github}" = "url" ]; then
  [ -n "${DIRECT_URL:-}" ] || { echo "config: SOURCE=url but DIRECT_URL is empty"; exit 1; }
  DL="$DIRECT_URL"
  echo "    direct URL: $DL"
else
  : "${GH_REPO:?set GH_REPO in config.env}"
  : "${GH_TAG:?set GH_TAG in config.env}"
  ASSET_GLOB="${ASSET_GLOB:-*.ipa}"
  API="https://api.github.com/repos/${GH_REPO}/releases/tags/${GH_TAG}"
  echo "    release: ${GH_REPO}@${GH_TAG}  asset: ${ASSET_GLOB}"
  AUTH=(); [ -n "${GITHUB_TOKEN:-}" ] && AUTH=(-H "Authorization: Bearer ${GITHUB_TOKEN}")
  # pick the newest asset whose name matches ASSET_GLOB
  DL="$(curl -fsSL "${AUTH[@]}" "$API" \
        | python3 -I -c "import sys,json,fnmatch;
d=json.load(sys.stdin);
a=[x for x in d.get('assets',[]) if fnmatch.fnmatch(x['name'], '${ASSET_GLOB}')];
a.sort(key=lambda x:x.get('updated_at',''), reverse=True);
print(a[0]['browser_download_url'] if a else '')")"
  [ -n "$DL" ] || { echo "no asset matching ${ASSET_GLOB} on ${GH_REPO}@${GH_TAG}"; exit 1; }
  echo "    found: $DL"
fi

echo "==> Downloading"
curl -fL --retry 3 -o "$WORK/in.ipa" "$DL"

echo "==> Patching"
STAMP="$(date +%Y%m%d-%H%M%S)"
OUT="$OUT_DIR/SideStore-nolimit-${STAMP}.ipa"
python3 -I scripts/patch_applimit.py "$WORK/in.ipa" "$OUT"

echo "==> Done"
echo "    patched IPA: $OUT"
echo "    (unsigned — sideload it the usual way; it resigns on install)"
