# Toontown: Anywhere for iPhone and iPad

The app bundles the Pygbag/WASM runtime and `anywhere_agent` bot modules in `Client/`, served locally through the `tta-local` WKWebView scheme.
The app no longer downloads its game page or bot implementation from the selected server. The selected server still provides the normal Toontown
code/resource packs, authentication and live game WebSocket.

- **Build:** `.github/workflows/ios-app.yml` builds `web/game` with Pygbag, patches the local page with the selected resource-server endpoint, and calls
  `webwrap/assemble.sh`; that script embeds `web/game/build/web` in the IPA and compiles `main.m` with `xcrun clang`; the runner label `xcode-27` builds against the real iOS 27 SDK (full-display mode on the iPhone Duo).
- **Ship:** SideStore / AltStore only, never the App Store. The release carries `altstore.json`, written by `panda_ios/make_source.py`; players add
  `https://github.com/lPuffyy/toontown-anywhere/releases/latest/download/altstore.json` once.
- **Screens:** landscape only, status bar and home indicator hidden, edge gestures deferred on every edge. On a two-screen phone (iPhone Duo) the
  scene's screen is not `UIScreen.mainScreen`; `TTARightMargin` keeps the page's buttons out of the strip that does not take taps, through
  `additionalSafeAreaInsets` (the page reads it as `env(safe-area-inset-right)`).
- **Icon:** `panda_ios/make_icon.py` draws it from `panda_ios/icon_source.jpg`; the Android and desktop builds use the same picture.

Release flow for every platform: [../desktop/RELEASING.md](../desktop/RELEASING.md).
