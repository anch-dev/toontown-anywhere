"""After pygbag has built the page (pygbag --build game), put our screens into it:
   python patch_web.py [ws url]      ("auto" for a hosted site: the page then connects to wss://<this site>/ws)"""
import base64
import os
import shutil
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
app = "game"       # the folder that holds main.py, built by pygbag into game/build/web
ws = sys.argv[1] if len(sys.argv) > 1 else "ws://localhost:8766"
resource_server = sys.argv[2] if len(sys.argv) > 2 else os.environ.get("TTA_RESOURCE_SERVER", "")
if resource_server:
    from urllib.parse import urlsplit
    _resource = urlsplit(resource_server.strip())
    if _resource.scheme not in ("http", "https") or not _resource.netloc:
        raise SystemExit("TTA_RESOURCE_SERVER must be an absolute http(s) URL")
    resource_server = _resource.scheme + "://" + _resource.netloc
if ws == "auto":
    if resource_server:
        from urllib.parse import urlsplit
        _u = urlsplit(resource_server)
        ws = ("wss" if _u.scheme == "https" else "ws") + "://" + _u.netloc + "/ws"
    else:
        ws = ""        # hosted build: the page works out the address itself (wss://<this site>/ws)
web = os.path.join(HERE, app, "build", "web")
index = os.path.join(web, "index.html")
s = open(index, encoding="utf-8").read()
import re
s = re.sub(r"ume_block\s*:\s*\d", "ume_block : 0", s)   # do not wait for a tap before starting Python (iOS Safari would wait forever behind our screens)
open(index, "w", encoding="utf-8").write(s)
# one viewport setting only: the page has two, and the second (height=device-height) cancels viewport-fit=cover (blue bars at the notch)
s = re.sub(r'<meta name="viewport" content="height=device-height, initial-scale=1.0">\s*', '', s)
s = s.replace('<meta name="viewport" content="width=device-width, initial-scale=1.0">',
              '<meta name="viewport" content="width=device-width, initial-scale=1.0, viewport-fit=cover, user-scalable=no">')
open(index, "w", encoding="utf-8").write(s)
if "tta-ui.js" not in s:
    s = s.replace('<meta name="viewport" content="width=device-width, initial-scale=1.0">',
                  '<meta name="viewport" content="width=device-width, initial-scale=1.0, viewport-fit=cover, user-scalable=no">', 1)
    s = s.replace("</head>", '<link rel="stylesheet" href="tta-ui.css">\n</head>', 1)
    s = s.replace("</body>", '<script>window.TTA_RESOURCE_SERVER = %r; window.TTA_WS = %r;</script>\n<script src="tta-icons.js"></script>\n<script src="tta-audio.js"></script>\n<script src="tta-ui.js"></script>\n</body>' % (resource_server, ws), 1)
    open(index, "w", encoding="utf-8").write(s)
# home-screen app: manifest, icons, iOS app tags
import json
for f in ("icon-180.png", "icon-192.png", "icon-512.png"):
    shutil.copy(os.path.join(HERE, f), os.path.join(web, f))
json.dump({"name": "Toontown: Anywhere", "short_name": "TT: Anywhere", "start_url": "./", "scope": "./", "display": "standalone",
           "orientation": "landscape", "background_color": "#1c4cc4", "theme_color": "#1c4cc4",
           "icons": [{"src": "icon-192.png", "sizes": "192x192", "type": "image/png"}, {"src": "icon-512.png", "sizes": "512x512", "type": "image/png"}]},
          open(os.path.join(web, "manifest.webmanifest"), "w"))
s = open(index, encoding="utf-8").read()
# (the Home Screen name comes from apple-mobile-web-app-title and the manifest, so the tab title can say what this is for searches)
s = re.sub(r"<title>[^<]*</title>", "<title>Play Toontown: Anywhere | Toontown in your browser</title>", s, count=1)
if 'name="description"' not in s:
    tags = "".join(t + chr(10) for t in (
        '<meta name="description" content="Play Toontown: Anywhere, a free fan-made Toontown, in your browser on iPhone, iPad, Android and PC.">',
        '<link rel="canonical" href="https://toontown.puffsco.com/play/">',
        '<meta property="og:title" content="Toontown: Anywhere: play Toontown on your phone">',
        '<meta property="og:description" content="Free, fan-made Toontown in your browser on iPhone, iPad, Android and PC.">',
        '<meta property="og:image" content="https://toontown.puffsco.com/play/icon-512.png">'))
    s = s.replace("</head>", tags + "</head>", 1)
if "apple-touch-icon" not in s:
    tags = "".join(t + chr(10) for t in (
        '<link rel="manifest" href="manifest.webmanifest">',
        '<link rel="apple-touch-icon" href="icon-180.png">',
        '<meta name="apple-mobile-web-app-title" content="TT: Anywhere">',
        '<meta name="apple-mobile-web-app-status-bar-style" content="black-translucent">',
        '<meta name="theme-color" content="#1c4cc4">'))
    s = s.replace("</head>", tags + "</head>", 1)
open(index, "w", encoding="utf-8").write(s)
for f in ("tta-ui.css", "tta-ui.js", "tta-audio.js", "tta-vorbis.js", "sw.js"):
    shutil.copy(os.path.join(HERE, f), os.path.join(web, f))
# CSS-relative UI artwork/fonts normally resolve under the hosted /_ui directory. The app page is local, so use the selected resource server.
if resource_server:
    css_path = os.path.join(web, "tta-ui.css")
    css = open(css_path, encoding="utf-8").read()
    css = css.replace("url(\"_ui/", "url(\"" + resource_server + "/_ui/")
    css = css.replace("url(_ui/", "url(" + resource_server + "/_ui/")
    open(css_path, "w", encoding="utf-8").write(css)
icons = {}
for name in ("discord", "reddit", "facebook", "sprint"):
    icons[name] = "data:image/png;base64," + base64.b64encode(open(os.path.join(HERE, "icons", name + ".png"), "rb").read()).decode()
open(os.path.join(web, "tta-icons.js"), "w").write("window.TTA_ICONS = " + repr(icons).replace("'", '"') + ";\n")
print("patched", index)
