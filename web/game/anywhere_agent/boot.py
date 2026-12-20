"""Entry point: call anywhere_agent.boot.install() once the client is running (after login is fine - it waits for localAvatar)."""
import builtins

_agent = None


def install(hud=True):
    global _agent
    if _agent is not None:
        return _agent
    from anywhere_agent.agent import Agent
    from anywhere_agent.live import World
    world = World()
    from anywhere_agent.store import Store
    _agent = Agent(world, log=print, store=Store())     # print -> console -> the app's shareable bot log; Store = saved settings and map
    base = builtins.base

    def _task(task):
        try:
            if _agent.hud is None and hud and world.ready():
                from anywhere_agent.hud import Hud
                _agent.hud = Hud(_agent)
            _agent.tick()
        except Exception as e:  # never let the bot take the game loop down
            _agent.say("tick error: %r" % (e,))
        return task.cont

    base.taskMgr.add(_task, "anywhere-agent")
    base.accept("f8", _agent.toggle)
    builtins.ttbot = _agent  # console / future relay access: ttbot.goto(x, y), ttbot.goto_npc(id), ttbot.auto_quests = True
    return _agent
