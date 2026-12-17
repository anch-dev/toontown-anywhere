# Toontown Anywhere Autobot

The bot is a client-side feature. The iOS and desktop app builds package the Pygbag runtime and `anywhere_agent` Python modules locally; the selected game server does not deliver or execute the bot implementation. The app launches its bundled client with `bot=1`, and automation starts paused. The server still handles normal authentication, game assets, and live game protocol traffic.

## In-game controls

- **BOT MENU** opens the single bot control panel.
- **F9** opens/closes the menu.
- **F8** pauses/resumes the bot.
- Any physical movement input pauses automation so the player can take over.

The menu provides:
- **Auto Tasks** — works the selected active ToonTask, or the first active task when set to All active tasks.
- **Auto Battles** — selects gags, chooses a Cog target, and runs when health falls below the safety threshold.
- **Cog Grind** — hunts nearby street Cogs independently of ToonTasks.
- **Select Task** — chooses one active ToonTask or returns to automatic task order.
- A live task queue and activity status.

## Implemented task adapters

- Visit and delivery tasks: travel to the destination NPC, interact through the game's NPC collision handler, and advance the NPC's quest dialogue.
- Completed tasks: navigate to the correct turn-in NPC and advance the completion dialogue.
- Standard Cog tasks: find matching Cogs by department/type, minimum level, skeleton status, and task location; travel through the client's link tunnels when a task is in another zone.
- Building tasks: find a matching exterior building by track/floor count, approach its real door, and enter through the normal door trigger. Battle automation handles the floors.
- Recover-item tasks: hunt the matching Cog holder or fish at a local fishing spot. Fishing aims casts at live pond targets and repeats until the required quest-item count is reached.
- NPC task/track choice screens: select an offered task and choose a gag track using the existing NPC callbacks. Track-choice quest objectives route to their target NPC and use that same track-choice handler.

## Known limitations

This is an incremental autonomous task engine, not a universal solver for every quest class. Boss objectives, gag-delivery/inventory tasks, some special NPC/HQ turn-ins, and one-off minigame or scripted objectives still need dedicated adapters. When the active quest has no supported adapter, the status line reports that rather than pretending the task is running.

The bot must be included in the app's bundled Pygbag client at build time. The installed app does not need the selected server to host bot files, menus, or automation scripts. The server must still provide a compatible Toontown game service and its normal assets.
