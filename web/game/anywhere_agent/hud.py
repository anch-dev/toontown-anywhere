"""Single in-game Bot Menu. Keep the play screen clear; all bot controls live in this panel."""
import builtins
import time


class Hud:
    def __init__(self, agent):
        from direct.gui.DirectGui import DirectButton, DirectFrame, DirectLabel, DirectOptionMenu
        from direct.gui.OnscreenText import OnscreenText
        from panda3d.core import LineSegs, TextNode, VBase4

        self.agent = agent
        self._LineSegs = LineSegs
        self._render = builtins.render
        self._Button = DirectButton
        self._Frame = DirectFrame
        self._Label = DirectLabel
        self._OptionMenu = DirectOptionMenu
        self._V4 = VBase4
        self._TextNode = TextNode
        self._OnscreenText = OnscreenText
        self._panel = None
        self._menu_labels = []
        self._menu_buttons = []
        self._line = None
        self._last_refresh = 0.0
        self.text = OnscreenText(
            text="BOT: PAUSED", pos=(0.03, -0.07), scale=0.042,
            fg=(1, 1, 0.4, 1), shadow=(0, 0, 0, 1),
            align=TextNode.ALeft, parent=builtins.base.a2dTopLeft, mayChange=True)
        self.logtext = OnscreenText(
            text="", pos=(0.03, 0.2), scale=0.032,
            fg=(0.8, 1, 0.8, 1), shadow=(0, 0, 0, 1),
            align=TextNode.ALeft, parent=builtins.base.a2dBottomLeft, mayChange=True)
        # Large, persistent tap target for phones/tablets. Keyboard shortcuts are optional;
        # every bot action remains reachable through this on-screen control.
        # Keep the launcher directly under aspect2d rather than a2dTopRight.
        # Some native/web safe-area anchor adjustments can move or clip a2dTopRight;
        # an aspect2d position derived from the current aspect ratio is stable.
        self.launcher = DirectButton(
            text="BOT MENU", text_scale=0.052, scale=1.0,
            frameSize=(-0.34, 0.34, -0.10, 0.10),
            pos=(builtins.base.getAspectRatio() - 0.40, 0, 0.78),
            parent=builtins.base.aspect2d, command=self.toggle_menu,
            frameColor=(0.12, 0.18, 0.28, 0.96),
            text_fg=(1, 1, 1, 1), relief=1, pressEffect=1,
            sortOrder=10000)
        self.launcher.setTag("anch", "1")
        builtins.base.accept("f9", self.toggle_menu)

    def toggle_menu(self):
        if self._panel is None:
            self._build_menu()
        if self._panel.isHidden():
            self._panel.show()
            self.refresh_menu(force=True)
        else:
            self._panel.hide()
        # taps on the menu's own buttons must not count as a human grabbing the controls
        self.agent.world.ignore_mouse = not self._panel.isHidden()

    @staticmethod
    def _share_available():
        try:
            import platform
            return getattr(platform.window, "ttaShareLog", None) is not None
        except Exception:
            return False

    def _share_log(self):
        try:
            import platform
            platform.window.ttaShareLog()
            self.agent.say("opened the diagnostic log share sheet")
        except Exception as e:
            self.agent.say("could not open the share sheet: %r" % (e,))

    def _label(self, text, pos, scale=0.043, color=(1, 1, 1, 1), parent=None):
        item = self._Label(
            text=text, text_align=self._TextNode.ALeft,
            text_fg=color, text_scale=scale, relief=None,
            pos=pos, parent=parent or self._panel)
        self._menu_labels.append(item)
        return item

    def _button(self, text, pos, command, width=0.78, color=(0.16, 0.25, 0.36, 1)):
        item = self._Button(
            text=text, text_scale=0.038, text_fg=(1, 1, 1, 1),
            frameColor=color, frameSize=(-width / 2, width / 2, -0.055, 0.055),
            pos=pos, parent=self._panel, command=command,
            relief=1, pressEffect=1)
        self._menu_buttons.append(item)
        return item

    def _build_menu(self):
        self._panel = self._Frame(
            parent=builtins.base.aspect2d,
            frameColor=(0.035, 0.055, 0.09, 0.97),
            frameSize=(-0.92, 0.92, -0.97, 0.82),
            pos=(0, 0, 0), relief=1)
        self._label("TOONTOWN AUTOBOT", (-0.82, 0, 0.69), 0.065, (1, 0.86, 0.35, 1))
        self._button("CLOSE", (0.69, 0, 0.70), self.toggle_menu, 0.28, (0.42, 0.15, 0.15, 1))
        self._label("AUTOMATION", (-0.82, 0, 0.53), 0.043, (0.55, 0.78, 1, 1))
        self._button("START / RESUME BOT", (-0.43, 0, 0.39), self.agent.resume, 0.72, (0.12, 0.42, 0.22, 1))
        self._button("PAUSE BOT", (0.43, 0, 0.39), lambda: self.agent.pause("menu"), 0.72, (0.48, 0.18, 0.18, 1))
        self._label("TASK MODES", (-0.82, 0, 0.22), 0.043, (0.55, 0.78, 1, 1))
        self._button("AUTO TASKS: OFF", (-0.43, 0, 0.08), self.agent.toggle_auto_quests, 0.72)
        self._button("AUTO BATTLES: ON", (0.43, 0, 0.08), self.agent.toggle_auto_battle, 0.72)
        self._button("COG GRIND: OFF", (0, 0, -0.055), self.agent.toggle_auto_cog_grind, 0.72, (0.28, 0.22, 0.12, 1))
        self._label("SELECT TASK", (-0.82, 0, -0.17), 0.043, (0.55, 0.78, 1, 1))
        self._task_items = self.agent.quest_options()
        self._task_menu = self._OptionMenu(
            parent=self._panel, items=self._task_items, initialitem=0,
            command=self.agent.select_task_label, scale=0.041,
            pos=(-0.77, 0, -0.28), highlightColor=(0.35, 0.48, 0.66, 1))
        self._label("TASK QUEUE", (-0.82, 0, -0.40), 0.043, (0.55, 0.78, 1, 1))
        self._queue = self._OnscreenText(
            text="Loading tasks...", pos=(-0.80, -0.51), scale=0.030,
            fg=(0.92, 0.94, 1, 1), shadow=(0, 0, 0, 0.8),
            align=self._TextNode.ALeft, mayChange=True, parent=self._panel)
        self._menu_labels.append(self._queue)
        self._label("ACTIVITY", (-0.82, 0, -0.63), 0.043, (0.55, 0.78, 1, 1))
        self._activity = self._OnscreenText(
            text="", pos=(-0.80, -0.70), scale=0.026,
            fg=(0.75, 0.9, 0.78, 1), shadow=(0, 0, 0, 0.8),
            align=self._TextNode.ALeft, mayChange=True, parent=self._panel)
        self._menu_labels.append(self._activity)
        self._share_button = None
        if self._share_available():
            self._share_button = self._button("SHARE DIAGNOSTIC LOG", (0, 0, -0.89), self._share_log, 0.86, (0.14, 0.30, 0.42, 1))
        self._panel.hide()

    def refresh_menu(self, force=False):
        if self._panel is None:
            return
        now = time.monotonic()
        if not force and now - self._last_refresh < 0.5:
            return
        self._last_refresh = now
        self._button_text(self.agent.auto_quests, self.agent.auto_battle, self.agent.auto_cog_grind)
        try:
            options = self.agent.quest_options()
            if options != self._task_items:
                self._task_items = options
                self._task_menu.setItems(options)
        except Exception:
            pass
        try:
            self._queue.setText(self.agent.quest_summary())
        except Exception:
            self._queue.setText("Task data unavailable.")
        try:
            self._activity.setText(self.agent.activity_summary())
        except Exception:
            self._activity.setText("Waiting for game state.")

    def _button_text(self, auto_quests, auto_battle, auto_cog_grind):
        # Mode buttons are stable references in creation order.
        if len(self._menu_buttons) >= 6:
            self._menu_buttons[3]["text"] = "AUTO TASKS: " + ("ON" if auto_quests else "OFF")
            self._menu_buttons[4]["text"] = "AUTO BATTLES: " + ("ON" if auto_battle else "OFF")
            self._menu_buttons[5]["text"] = "COG GRIND: " + ("ON" if auto_cog_grind else "OFF")

    def update(self, status, log_lines, target_pos, my_pos):
        self.text.setText(status)
        self.logtext.setText("\n".join(log_lines))
        if self._panel is not None and not self._panel.isHidden():
            self.refresh_menu()
        if self._line is not None:
            self._line.removeNode()
            self._line = None
        if target_pos and my_pos and not self.agent.paused:
            ls = self._LineSegs()
            ls.setThickness(3)
            ls.setColor(1, 0.9, 0.1, 1)
            ls.moveTo(my_pos[0], my_pos[1], my_pos[2] + 1.0)
            ls.drawTo(target_pos[0], target_pos[1], target_pos[2] + 1.0)
            self._line = self._render.attachNewNode(ls.create())
            self._line.setLightOff()
