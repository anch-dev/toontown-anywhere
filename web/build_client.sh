#!/usr/bin/env bash
# Builds the browser page with pygbag under the app name the game's downloader expects.
#
# pygbag names its archives (game.apk / game.tar.gz) and the Python working folder (/data/data/<name>/assets/) after the folder it is
# given. web/tta-ui.js writes the downloaded game code and resources into /data/data/game_ot/assets/, so the page must be built from a
# folder called game_ot. Built from "game" instead, Python starts in /data/data/game/assets/ and cannot find toontown/ or etc/Configrc.prc.
#
# Result: web/game/build/web/ (where patch_web.py, the iOS/desktop bundlers and the dev server already look), with game_ot.apk inside.
# Usage: bash web/build_client.sh        (needs pygbag==0.9.3 and pytz)
set -euo pipefail
cd "$(dirname "$0")"
APP=game_ot
rm -rf "$APP"
cp -R game "$APP"
rm -rf "$APP/build"
pygbag --build "$APP"
rm -rf game/build/web
mkdir -p game/build
cp -R "$APP/build/web" game/build/web
rm -rf "$APP"
[ -f "game/build/web/$APP.apk" ] || { echo "FATAL: game/build/web/$APP.apk was not produced" >&2; exit 1; }
grep -q "archive *: *\"$APP\"" game/build/web/index.html || { echo "FATAL: index.html does not load the $APP archive" >&2; exit 1; }
grep -q "/data/data/$APP/assets/" tta-ui.js || { echo "FATAL: tta-ui.js no longer writes game files under /data/data/$APP/assets/; keep it and this script in step" >&2; exit 1; }
echo "built web/game/build/web (app name $APP)"
