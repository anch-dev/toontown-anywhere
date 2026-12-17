"""The diagnostic-log share button lives in the bot menu and reaches the iOS share sheet through three pieces that must stay in step."""
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def read(rel):
    return (ROOT / rel).read_text(encoding="utf-8")


class DiagnosticsBridgeTests(unittest.TestCase):
    def test_the_floating_native_button_is_gone(self):
        self.assertNotIn("logButton", read("ios/webwrap/main.m"))
        self.assertNotIn("Share startup log", read("ios/webwrap/main.m"))

    def test_menu_button_page_function_and_native_handler_agree(self):
        self.assertIn("SHARE DIAGNOSTIC LOG", read("web/game/anywhere_agent/hud.py"))
        self.assertIn("ttaShareLog", read("web/game/anywhere_agent/hud.py"))
        self.assertIn("window.ttaShareLog", read("web/tta-ui.js"))
        self.assertIn("messageHandlers.ttaShare", read("web/tta-ui.js"))
        m = read("ios/webwrap/main.m")
        self.assertIn('name:@"ttaShare"', m)
        self.assertIn('isEqualToString:@"ttaShare"', m)

    def test_bot_lines_are_forwarded_and_shared(self):
        self.assertIn("PY\\| \\[bot\\] ", read("web/tta-ui.js"))
        m = read("ios/webwrap/main.m")
        self.assertIn("Toontown-Bot-Log.txt", m)
        self.assertIn('containsString:@"[bot]"', m)
        self.assertIn("log=print", read("web/game/anywhere_agent/boot.py"))

    def test_share_button_is_the_last_thing_in_the_menu(self):
        hud = read("web/game/anywhere_agent/hud.py")
        self.assertGreater(hud.index("SHARE DIAGNOSTIC LOG"), hud.index('self._label("ACTIVITY"'))


if __name__ == "__main__":
    unittest.main()
