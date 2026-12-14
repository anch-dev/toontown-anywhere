# Toontown Anywhere Autobot

The bot is an optional layer on the existing Toontown: Anywhere client. It is installed only when the web client is launched with `bot=1`, and it starts paused. It does not replace the login page, authentication, renderer, or game controls.

## In-game controls

- **BOT MENU** opens the single bot control panel.
- **F9** opens/closes the menu.
- **F8** pauses/resumes the bot.
- Any physical movement input pauses automation so the player can take over.

The menu provides:
- **Auto Tasks** — works the selected active ToonTask, or the first active task when set to All active tasks.
- **Auto Battles** — selects gags, chooses a Cog target, and runs when health is below the configured safety threshold.
- **Cog Grind** — hunts nearby street Cogs independently of ToonTasks.
- **Select Task** — chooses one active ToonTask or returns to automatic task order.
- A live task queue and activity status.

## Implemented task adapters

- Visit and delivery tasks: travel to the destination NPC, interact through the game's NPC collision handler, and advance the NPC's quest dialogue.
- Completed tasks: navigate to the correct turn-in NPC and advance the completion dialogue.
- Standard Cog tasks: find matching Cogs by department/type, minimum level, skeleton status, and task location; travel through the client's link tunnels when a task is in another zone.
- Building tasks: find a matching exterior building by track/floor count, approach its real door, and enter through the normal door trigger. Battle automation handles the floors.
- Recover-item tasks: hunt the matching Cog holder or fish at a local fishing spot. Fishing aims casts at live pond targets and repeats until the required quest-item count is reached.
- NPC task/track choice screens: select an offered task and choose a gag track using the existing NPC callbacks.

## Known limitations

This is an incremental autonomous task engine, not a universal solver for every quest class. Boss objectives, gag-delivery/inventory tasks, some special NPC/HQ turn-ins, and other one-off minigame or scripted objectives still need dedicated adapters. When the active quest has no supported adapter, the status line reports that rather than pretending the task is running.

The bot must be deployed with this bot-enabled web client build. A normal unmodified Toontown: Anywhere page ignores the bot integration even if the URL contains `bot=1`.
