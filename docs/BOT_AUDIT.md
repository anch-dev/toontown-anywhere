# Autobot audit

Scope: every control in the in-game Bot Menu (`web/game/anywhere_agent/hud.py`) and every task type the planner
(`agent.py`) can meet. The bot, its menu and its logic are bundled in the client and run locally on iOS and desktop; the
package makes no network calls (no `urllib`, `requests`, `fetch` or sockets in `anywhere_agent/`). The game server is only
used through the game's own client code (login, zones, battles, quest and shop dialogs).

**Verification key.** *Unit* = covered by the offline tests with a simulated client. *Source* = the call was checked
against the Open Toontown client source. *Device* = verified on a real iOS/desktop client. **No row is *Device* verified yet.**

## Menu controls

| Control | Handler | What it really does | Failure / cancel handling | Status |
|---|---|---|---|---|
| BOT MENU button, F9 | `Hud.toggle_menu` | Builds the panel on first open, then shows/hides it | Opening it crashed (`TextNode` undefined in `_build_menu`); **fixed**, and CI now runs pyflakes so this class of bug fails the build | Implemented; Unit (static check); Device: not yet |
| CLOSE | `Hud.toggle_menu` | Hides the panel | none needed | Implemented |
| START / RESUME BOT | `Agent.resume` | Clears the pause; 0.35 s grace before takeover detection | Any real key/mouse/touch-stick input pauses it again | Implemented; Unit |
| PAUSE BOT | `Agent.pause("menu")` | Pauses and releases every held control | n/a | Implemented; Unit |
| AUTO TASKS | `Agent.toggle_auto_quests` | Enables the task planner, NPC dialogs and fishing | Blocked/unsupported tasks are listed in the menu instead of silently skipped | Implemented for the task types below |
| AUTO BATTLES (default on) | `Agent.toggle_auto_battle` | Picks gags/targets through the game's TownBattle handlers; runs below 30% HP | Reports a failed step in the log; passes when out of gags | Implemented; Unit + Source |
| COG GRIND | `Agent.toggle_auto_cog_grind` | Walks to the nearest live Cog, or roams through tunnels to find one | Waits and reports when no Cog is loaded | Implemented; Device: not yet |
| SELECT TASK | `Agent.select_task_label` | Restricts the planner to one active task | Falls back to all tasks when that task disappears | Implemented; Unit |
| Task queue / Activity text | `quest_summary`, `activity_summary` | Read-only status; activity text now also lists tasks the bot cannot automate | n/a | Implemented |

Takeover on iOS touch: the thumb stick and arrows of the web client bypass `inputState`, so `World.physical_down` also reads
`webui_core._analog/_dirs`. Menu buttons are normal DirectGui buttons; whether taps reach them on iOS is **not verified**.

## Task types

| Task (Quests.py class) | How the bot handles it | Status |
|---|---|---|
| Visit / DeliverItem / TrackChoice | Walk to the target NPC (or through its building door, or across hoods), talk, advance dialogue, pick the offered task or gag track | Implemented; Unit (walking, doors); dialogue paths Source only |
| **Turn in at "Toon HQ"** (`to_npc` 1000), **"any tailor"** (999), **"any NPC"** (1) | Matches a loaded NPC by type (the game's `npcMatches` rule), else enters the HQ/tailor building through its door, then talks | **New**; Unit + Source |
| **Picking up new tasks** | With fewer tasks than the carry limit, visits the HQ officer; rate-limited (90 s) and stops after 3 visits that add nothing | **New**; Unit |
| **Leaving shops/HQ** | After 4 s inside a toon building with nothing to do, walks to the interior door and leaves | **New**; Unit |
| Building (Cog buildings) | Walks to a matching building door and enters | Implemented earlier; the battle inside the building is not separately verified |
| Cog / Cog level / Cog track / Skelecog | Walks to a matching Cog; battles through TownBattle | Implemented earlier; Device: not yet |
| RecoverItem (fish) | Walks to a fishing spot and runs the fishing adapter | Implemented earlier; Device: not yet |
| RecoverItem (Cog drops) | Walks to matching Cogs | Implemented earlier |
| **DeliverGagQuest** | Reads the gag type and count from the quest. Holds them: delivers. Missing: walks to the Gag Shop clerk, buys one gag per jellybean through the shop's own `inventory-selection` event, leaves, delivers. Gives up with a reason if nothing is bought three times in a row (no jellybeans, pouch full, gag not unlocked) | **New**; Unit + Source |
| **Trolley / MinigameNewbie** | Walks to the playground trolley and boards it; then waits through the trolley, minigame and score screens without steering. It does **not play** minigames: it idles through them, which counts for "play a minigame" tasks | **New**; Unit; the idle-through assumption is unverified |
| **Waiting states** | Any state other than walk/swim (loading, minigame, shops, dialogs) holds no controls; pauses and asks for help after 8 minutes | **New**; Unit |
| Boss objectives (VP, CFO, Supervisor, Foreman, Rescue) | **Not automated.** Reported in the menu ("do this one by hand") and skipped so other tasks continue | Missing |
| Factory, Mint, CogPart, Friend, Mailbox, Phone | **Not automated.** Reported by name in the menu and skipped | Missing |

Known gaps: the bot does not choose rewards with logic beyond the game's defaults, does not restock or buy gags except for
delivery tasks, does not handle being sad (it will fight at low HP by running), and cannot enter Cog HQs.
