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

    # ---- widgets ----
    BG = (0.035, 0.055, 0.09, 0.97)
    ACCENT = (0.55, 0.78, 1, 1)
    ON = (0.12, 0.42, 0.22, 1)
    OFF = (0.20, 0.24, 0.32, 1)
    TABS = ("CONTROL", "TASKS", "GAGS", "MAP", "LOG")
    TRACKS = ((3, "SOUND"), (4, "THROW"), (5, "SQUIRT"), (6, "DROP"))

    def _label(self, text, pos, scale=0.043, color=(1, 1, 1, 1), parent=None):
        item = self._Label(
            text=text, text_align=self._TextNode.ALeft,
            text_fg=color, text_scale=scale, relief=None,
            pos=pos, parent=parent or self._panel)
        self._menu_labels.append(item)
        return item

    def _text(self, parent, pos, scale=0.031, color=(0.92, 0.94, 1, 1)):
        item = self._OnscreenText(
            text="", pos=pos, scale=scale, fg=color, shadow=(0, 0, 0, 0.8),
            align=self._TextNode.ALeft, mayChange=True, parent=parent)
        self._menu_labels.append(item)
        return item

    def _button(self, text, pos, command, width=0.78, color=(0.16, 0.25, 0.36, 1), parent=None, scale=0.038, height=0.055):
        item = self._Button(
            text=text, text_scale=scale, text_fg=(1, 1, 1, 1),
            frameColor=color, frameSize=(-width / 2, width / 2, -height, height),
            pos=pos, parent=parent or self._panel, command=command,
            relief=1, pressEffect=1)
        self._menu_buttons.append(item)
        return item

    @staticmethod
    def _set_on(button, label, on):
        button["text"] = "%s: %s" % (label, "ON" if on else "OFF")
        button["frameColor"] = Hud.ON if on else Hud.OFF

    def _build_menu(self):
        a = self.agent
        self._panel = self._Frame(parent=builtins.base.aspect2d, frameColor=self.BG, frameSize=(-1.0, 1.0, -0.96, 0.88), pos=(0, 0, 0), relief=1)
        self._label("TOONTOWN AUTOBOT", (-0.93, 0, 0.78), 0.062, (1, 0.86, 0.35, 1))
        self._header = self._text(self._panel, (0.02, 0.78), 0.030, (0.75, 0.9, 0.78, 1))
        self._button("CLOSE", (0.80, 0, 0.80), self.toggle_menu, 0.30, (0.42, 0.15, 0.15, 1))
        # always visible: run controls and the three modes
        self._b = {}
        self._b["start"] = self._button("START", (-0.62, 0, 0.64), a.resume, 0.58, self.ON, scale=0.044, height=0.065)
        self._b["pause"] = self._button("PAUSE", (0.0, 0, 0.64), lambda: a.pause("menu"), 0.58, (0.48, 0.18, 0.18, 1), scale=0.044, height=0.065)
        self._b["verbose"] = self._button("LOG: ON", (0.62, 0, 0.64), a.toggle_verbose, 0.58, self.ON, scale=0.036, height=0.065)
        self._b["tasks"] = self._button("TASKS", (-0.705, 0, 0.50), a.toggle_auto_quests, 0.45, scale=0.031)
        self._b["battles"] = self._button("BATTLES", (-0.235, 0, 0.50), a.toggle_auto_battle, 0.45, scale=0.031)
        self._b["grind"] = self._button("GRIND", (0.235, 0, 0.50), a.toggle_auto_cog_grind, 0.45, scale=0.031)
        self._b["fish"] = self._button("FISH", (0.705, 0, 0.50), a.toggle_auto_fish, 0.45, scale=0.031)
        # tabs
        self._tab_buttons, self._tab_frames = {}, {}
        for i, name in enumerate(self.TABS):
            x = -0.80 + i * 0.40
            self._tab_buttons[name] = self._button(name, (x, 0, 0.36), (lambda n=name: self.show_tab(n)), 0.37, self.OFF, scale=0.034)
            fr = self._Frame(parent=self._panel, frameColor=(0, 0, 0, 0), frameSize=(-1.0, 1.0, -0.80, 0.28), pos=(0, 0, 0), relief=None)
            self._tab_frames[name] = fr
        self._build_control(self._tab_frames["CONTROL"])
        self._build_tasks(self._tab_frames["TASKS"])
        self._build_gags(self._tab_frames["GAGS"])
        self._build_map(self._tab_frames["MAP"])
        self._build_log(self._tab_frames["LOG"])
        # the share button sits at the bottom of the menu on every tab
        self._share_button = None
        if self._share_available():
            self._share_button = self._button("SHARE DIAGNOSTIC LOG", (0, 0, -0.88), self._share_log, 1.1, (0.14, 0.30, 0.42, 1), scale=0.040, height=0.06)
        self._tab = "CONTROL"
        self.show_tab("CONTROL")
        self._panel.hide()

    def _build_control(self, f):
        self._label("STATUS", (-0.93, 0, 0.20), 0.040, self.ACCENT, f)
        self._c_status = self._text(f, (-0.92, 0.13), 0.034)
        self._label("THIS SESSION", (-0.93, 0, -0.30), 0.040, self.ACCENT, f)
        self._c_stats = self._text(f, (-0.92, -0.37), 0.031)
        self._label("The bot stops when you use the movement keys or thumb stick. Tap START to hand control back.", (-0.93, 0, -0.74), 0.026, (0.7, 0.75, 0.85, 1), f)

    def _build_tasks(self, f):
        self._label("SELECT TASK", (-0.93, 0, 0.20), 0.040, self.ACCENT, f)
        self._task_items = self.agent.quest_options()
        self._task_menu = self._OptionMenu(parent=f, items=self._task_items, initialitem=0, command=self.agent.select_task_label,
                                           scale=0.042, pos=(-0.88, 0, 0.10), highlightColor=(0.35, 0.48, 0.66, 1))
        self._label("TASK QUEUE", (-0.93, 0, -0.04), 0.040, self.ACCENT, f)
        self._queue = self._text(f, (-0.92, -0.11), 0.031)

    def _build_gags(self, f):
        a = self.agent
        self._label("STRATEGY", (-0.93, 0, 0.20), 0.040, self.ACCENT, f)
        for i, (mode, label) in enumerate((("efficient", "EFFICIENT"), ("strongest", "STRONGEST"), ("train", "TRAIN"))):
            self._b["mode_" + mode] = self._button(label, (-0.60 + i * 0.60, 0, 0.10), (lambda m=mode: a.set_gag_mode(m)), 0.56, self.OFF, f, 0.036)
        self._label("ATTACK WITH", (-0.93, 0, -0.02), 0.040, self.ACCENT, f)
        self._label("USE FIRST", (-0.93, 0, -0.22), 0.040, self.ACCENT, f)
        self._label("TRAIN (build this track)", (-0.93, 0, -0.42), 0.040, self.ACCENT, f)
        for i, (t, label) in enumerate(self.TRACKS):
            x = -0.72 + i * 0.48
            self._b["use_%d" % t] = self._button(label, (x, 0, -0.10), (lambda t=t: a.toggle_gag_track(t)), 0.45, self.OFF, f, 0.034)
            self._b["first_%d" % t] = self._button(label, (x, 0, -0.30), (lambda t=t: a.move_track_first(t)), 0.45, self.OFF, f, 0.034)
            self._b["train_%d" % t] = self._button(label, (x, 0, -0.50), (lambda t=t: a.set_train_track(t)), 0.45, self.OFF, f, 0.034)
        self._b["train_none"] = self._button("OFF", (-0.72 + 4 * 0.48 - 0.06, 0, -0.50), (lambda: a.set_train_track(None)), 0.30, self.OFF, f, 0.034)
        self._b["reserve"] = self._button("KEEP TOP GAG", (-0.45, 0, -0.66), a.toggle_reserve_uber, 0.90, self.OFF, f, 0.034)
        self._g_summary = self._text(f, (0.02, -0.64), 0.026)

    def _build_map(self, f):
        a = self.agent
        self._label("WHERE", (-0.93, 0, 0.20), 0.040, self.ACCENT, f)
        self._m_text = self._text(f, (-0.92, 0.13), 0.030)
        self._b["scan"] = self._button("SCAN HERE NOW", (-0.50, 0, -0.68), a.scan_now, 0.80, self.OFF, f, 0.034)
        self._b["forget"] = self._button("FORGET MAP", (0.50, 0, -0.68), a.forget_map, 0.80, (0.42, 0.15, 0.15, 1), f, 0.034)

    def _build_log(self, f):
        self._label("ACTIVITY", (-0.93, 0, 0.20), 0.040, self.ACCENT, f)
        self._activity = self._text(f, (-0.92, 0.13), 0.028, (0.75, 0.9, 0.78, 1))

    # ---- tabs ----
    def show_tab(self, name):
        self._tab = name
        for n, fr in self._tab_frames.items():
            (fr.show if n == name else fr.hide)()
            self._tab_buttons[n]["frameColor"] = (0.20, 0.36, 0.58, 1) if n == name else self.OFF
        self.refresh_menu(force=True)

    # ---- refresh ----
    def refresh_menu(self, force=False):
        if self._panel is None:
            return
        now = time.monotonic()
        if not force and now - self._last_refresh < 0.5:
            return
        self._last_refresh = now
        a = self.agent
        try:
            self._header.setText("PAUSED" if a.paused else "RUNNING")
            self._set_on(self._b["tasks"], "TASKS", a.auto_quests)
            self._set_on(self._b["battles"], "BATTLES", a.auto_battle)
            self._set_on(self._b["grind"], "GRIND", a.auto_cog_grind)
            self._set_on(self._b["fish"], "FISH", a.auto_fish)
            self._set_on(self._b["verbose"], "LOG", a.verbose)
            self._b["start"]["frameColor"] = self.OFF if not a.paused else self.ON
            self._b["pause"]["frameColor"] = (0.48, 0.18, 0.18, 1) if not a.paused else self.OFF
        except Exception:
            pass
        tab = self._tab
        try:
            if tab == "CONTROL":
                self._c_status.setText(a.status_summary())
                self._c_stats.setText(a.session_summary())
            elif tab == "TASKS":
                options = a.quest_options()
                if options != self._task_items:
                    self._task_items = options
                    self._task_menu.setItems(options)
                self._queue.setText(a.quest_summary())
            elif tab == "GAGS":
                p = a.gag_prefs
                for m in ("efficient", "strongest", "train"):
                    self._b["mode_" + m]["frameColor"] = self.ON if p.mode == m else self.OFF
                for t, _ in self.TRACKS:
                    self._b["use_%d" % t]["frameColor"] = self.ON if t in p.enabled else self.OFF
                    self._b["first_%d" % t]["frameColor"] = self.ON if p.order and p.order[0] == t else self.OFF
                    self._b["train_%d" % t]["frameColor"] = self.ON if p.train == t else self.OFF
                self._b["train_none"]["frameColor"] = self.ON if p.train is None else self.OFF
                self._set_on(self._b["reserve"], "KEEP TOP GAG IN RESERVE", p.reserve_uber)
                self._g_summary.setText(a.gag_summary())
            elif tab == "MAP":
                self._m_text.setText(a.map_summary())
            elif tab == "LOG":
                self._activity.setText(a.activity_summary() + "\n\n" + "\n".join(list(a.log)[-8:]))
        except Exception as e:
            try:
                self._activity.setText("menu refresh failed: %r" % (e,))
            except Exception:
                pass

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
