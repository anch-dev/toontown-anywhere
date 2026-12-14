"""On-screen overlay: status text, event log, a line to the current target, and Pause/Resume buttons."""


class Hud:
    def __init__(self, agent):
        from direct.gui.DirectGui import DirectButton
        from direct.gui.OnscreenText import OnscreenText
        from panda3d.core import LineSegs, TextNode
        import builtins
        self.agent = agent
        self._LineSegs = LineSegs
        self._render = builtins.render
        self.text = OnscreenText(text="", pos=(-1.3, 0.9), scale=0.045, fg=(1, 1, 0.4, 1), shadow=(0, 0, 0, 1),
                                 align=TextNode.ALeft, parent=builtins.base.a2dTopLeft, mayChange=True)
        self.text.setPos(0.03, -0.07)
        self.logtext = OnscreenText(text="", pos=(0.03, 0.2), scale=0.04, fg=(0.8, 1, 0.8, 1), shadow=(0, 0, 0, 1),
                                    align=TextNode.ALeft, parent=builtins.base.a2dBottomLeft, mayChange=True)
        self.btn = DirectButton(text="BOT", scale=0.05, pos=(-0.2, 0, -0.1), parent=builtins.base.a2dTopRight,
                                command=agent.toggle, frameColor=(0.2, 0.2, 0.2, 0.7), text_fg=(1, 1, 1, 1))
        self._line = None

    def update(self, status, log_lines, target_pos, my_pos):
        self.text.setText(status)
        self.logtext.setText("\n".join(log_lines))
        self.btn["text"] = "BOT: " + ("PAUSED" if self.agent.paused else "AUTO")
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
