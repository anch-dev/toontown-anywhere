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

## Navigation and diagnostics (rewritten after on-device testing)

**Before:** the bot steered in a straight line at its target and, when stuck, turned right for a moment. Any wall, building corner or
fence in between froze it, and four failed recoveries paused the whole bot. Arrival was a fixed 1.5 m, which solid NPCs and doors
often never allowed.

**Now** (`nav.py`, wired in by `agent.py`; the game adapter adds `probe_free`):
- **Probing:** 16 short collision segments per sample against the game's wall mask (the forward arc is probed at body width).
- **Memory + routing:** probes build a 1 m map of walls and open space; A* routes around known walls and treats unexplored ground as open,
  so the toon heads straight at the target until it discovers an obstacle, then goes around it. This is what gets it out of dead ends.
- **Recovery:** not moving while trying to -> back up and turn, alternating or toward the open side; escalating.
- **Giving up:** a walled-in target, repeated recoveries, or a long time with neither new ground nor a shorter distance makes the bot
  drop *that target* for 2 minutes and pick another. It pauses (with the reason) only after four give-ups in a row.
- **Arrival:** per target type (NPC 3.0 m, door 2.8 m, trolley 3.5 m, Cog 3.0 m, fishing spot 2.5 m). If it gives up within 2.5x the radius,
  it still tries the interaction, which covers solid NPCs and doors.
- **Other fixes:** a target that vanishes is dropped after 6 s; a failed battle step is retried instead of being marked handled; taps on the
  bot menu no longer count as a human taking over; the planner runs at 10 Hz so the browser Python stays responsive.

**Diagnostics:** the floating native "Share startup log" button is removed. The bot menu has **SHARE DIAGNOSTIC LOG** at the bottom
(iOS app only; hidden elsewhere). It opens the share sheet with the startup log and a separate **Toontown-Bot-Log.txt** holding the bot's
own lines (`[bot] ...`: goals, give-ups, recoveries, and a status heartbeat every 20 s with position and heading).

Verification: unit tests drive the navigator through simulated walls, gaps, a U-shaped trap, a dead end and a sealed box, and 97/97 random
reachable obstacle fields (about 1.5 ms per decision on a desktop Python). **Not verified on a device:** how the real game's collision geometry
responds to the probes (walls only: the probe uses the game's wall mask, so low obstacles that use other masks are invisible to it and are
handled by the stuck recoveries).

## Fixes from the first on-device bot log

- **Tunnels never worked.** The game registers a tunnel's trigger as `handler(requestStatus, collEntry)`. The bot sent the event with no
  arguments, so every attempt raised a `TypeError` that the bot reported as "tunnel is not ready". It now sends the event with its collision
  entry, and a failure logs the real reason. (`tests/test_live_adapter.py` reproduces the old failure and the fix.)
- **"Target is walled in" on tunnels.** A tunnel mouth, door or NPC sits inside solid geometry, so the exact goal point looked unreachable.
  The planner now ends a route once it is within the arrival radius and ignores walls just around the goal.
- **Touches paused the bot.** Any finger on the screen counted as a mouse press and therefore as "a human took over", so the bot could stop
  as soon as the menu was closed. Only real movement input (keyboard movement keys, the on-screen thumb stick, or another source holding a
  movement control) pauses it now, and the pause message names which one.
- **Silent idling.** With nothing to do the bot said only "idle (no goal)". It now says why (for example "task 2150 (VisitQuest): waiting for
  target NPC zone or NPC load", or "turn on AUTO TASKS or COG GRIND") and logs each change to the bot log.

## Fixes from the second on-device bot log (tunnels working, battles working)

The log showed the bot using tunnels, picking a Cog, fighting it with throw gags, and running at low laff. Problems found:
- **"Walled in" after 2 seconds on far targets.** The route search stopped at a node budget and a search window that were too small for a
  whole hood, and reported that as "sealed". The planner is now weighted A* with a wider window, returns a partial route toward the
  closest point reached when it runs out of budget, and only calls a target walled in after the reachable area was fully searched and
  stayed sealed for 6 seconds.
- **The map was forgotten at every new goal.** It is kept now, and dropped only after a jump of more than 40 m (a tunnel or teleport).
- **Hunting at 8 of 27 laff.** Below 50% laff the bot now goes to the hood's playground and waits until 85% before fighting again; if laff is
  not rising after 75 s it carries on (the assumption that laff regenerates in playgrounds is **not verified**).
- **Waiting 6 s on a Cog that had already vanished.** Cogs, the trolley and fishing spots are dropped after 1.5 s; NPCs and doors still
  get 6 s to load.

## Update 3: gag choice, laff, human-like steering, world knowledge, new menu, logging

**Gag choice** (`gagpick.py`, uses the game's real damage/accuracy tables for the toon's experience)
- The old picker always chose the highest-level gag, so it spent wedding cakes (level 6, a flat 120 damage) on Cogs a birthday cake
  (48 to 100) already defeats. The default strategy is now **efficient**: the cheapest gag expected to finish the target (cost = level
  divided by the square root of accuracy, nudged by track priority), group gags when they finish several Cogs, weakest Cog first, and
  top-level gags kept in reserve unless nothing else can do the job.
- Preferences (saved): strategy **efficient / strongest / train**, which tracks may be used, which track goes first, a **train** track
  (picks the highest level that does not waste more than twice the Cog's health; experience per hit is level + 1), and the reserve switch.
- Every choice is logged with its reason, for example "kills birthday cake (74 dmg vs 42 hp); wedding cake kept in reserve".

**Laff:** resting in a playground now walks to laff treasures and collects them instead of waiting.

**Steering** (`steer.py`, `nav.py`): turns are short pulses sized to the angle, with a coast afterwards, no immediate reversals, forward kept
through gentle turns, and a slow 2 degree aim drift so paths are not ruler-straight. The planner keeps to its route, only looks ahead
for waypoints, keeps away from walls, and no longer treats turning on the spot as "stuck". Simulated walks around obstacles have about
40 to 50 percent fewer direction changes at about the same speed. A target the toon cannot get closer to (a solid NPC) is accepted as
"close enough" after 6 s instead of being circled.

**World knowledge** (`worldmap.py`): the bot learns tunnel links and the Cogs on each street as it travels and saves them between
sessions. A task that needs a particular Cog gets streets ranked by: recent matching sighting, then unexplored streets (nearest, preferring
hoods where that department was seen), then streets last scanned long ago; a street just checked without a match is left alone for four
minutes. Cog grinding and Cog-building searches use the same ranking. Donald's Dock (and every other hood) is covered because the map
is learned from what the toon actually sees, not hard-coded. Trolley tasks go to the playground instead of roaming.

**Menu:** tabs for Control, Tasks, Gags, Map and Log; start/pause and the three modes always visible; the share button fixed at the
bottom of every tab (iOS app only).

**Logging:** verbose logging is on by default and written to the shareable bot log automatically (rate limited): map entries, search
decisions, plan changes, navigation status changes, battles, a one-line session summary every minute. A button in the menu turns it off.

**Not verified on a device:** the tabbed layout (only exercised against stand-ins for the GUI toolkit), the real gag stat calls
(`getAvPropDamage`, `checkGagBonus`), treasure collecting, and the tunnel/Cog scanning calls. Gag damage uses organic bonuses when the game
reports them. Building searches only have "found / not found" notes per street, not per-building details.

## Fix: "circles through the tunnels instead of looking for the Cog"

Cause: a street's Cogs only exist on the client while the toon is near them (the street is cut into visibility groups), but the search
noted a street as "checked, nothing" as soon as it arrived, on the strength of the few Cogs loaded around the tunnel mouth, and moved
on. Street to playground to street, forever.

Now: in a street that could satisfy the task, the bot walks the street first, to the middle of each visibility group (read from the
street loader; the tunnel mouths are the fallback), scanning as it goes, and takes the Cog the moment a match loads. Only a fully
walked street is recorded as empty, and then left alone for four minutes. A bot that starts in an unmapped street goes through its
unvisited tunnels to discover the rest of the world instead of stalling. The log now says what it is doing at each step
("exploring Barnacle Boulevard for m Cog (1 of 4 areas covered)", "no usable m Cog here: 3 Cog(s) loaded, 0 match ...").
Verified only against a simulated street where Cogs load by distance (`tests/test_cog_search.py`); not on a device.

## Fix: "keeps entering random buildings or aiming for tunnels"

Likely cause (no log from that session): doors, tunnel mouths and NPCs fire when walked into, and the route planner did not know where
they were. A route along a street front brushed a door, and an exploration waypoint near a street end sat on a tunnel mouth.

Now the planner keeps out of a radius around every door (5 m), tunnel mouth (9 m), NPC (4 m) and trolley (6 m) unless it is the target;
exploration waypoints are moved outside those radii; any zone change the bot did not choose is counted and logged ("entered X by
accident ... while heading for Y"); and a building entered by accident is left after 1.2 s. **The radii are estimates, not measured on a
device.** If accidents still show up in the log, that line says what the bot was heading for, and the radius for that trigger can be tuned.

## Auto fishing

A **FISH** button next to the other modes. While on, it takes priority over tasks and grinding: walk to a free pier, aim at the nearest
fish shadow and cast (through the pier's own state machine), repeat; when the bucket is full, get off the pier, walk to the
Fisherman in the playground and sell everything; return and carry on. If the jellybeans run out it sells what it carries first, and
with nothing to sell it pauses and says why. From a street with no free pier it goes to the hood's playground.

Fixed while building this: the existing fishing code (also used by fishing tasks) set the cast heading with `atan2(dx, dy)`, which in
Panda3D aims at the **mirror image** of the fish; it now uses the same heading rule as walking. It also now steps onto the pier through
the same path as walking into it, gets off through the exit button's path, and skips piers someone else is on.

**Not verified on a device:** pier entry, cast power and aim, the Fisherman's sell window, and bucket size / jellybean reads.

## Fishing accuracy, catches and selling (after on-device testing: casts were just off)

- **Aim:** the bob starts 3 units ahead of the pier's aiming node; the old maths ignored that, so casts overshot by about 3 units, more
  than a fish shadow's radius. `fishaim.py` now uses the game's own flight formula, aims where the shadow will be when the bob lands
  (wind-up plus flight, about 1.5 s, read from the shadow's swim interval), prefers resting shadows, and recasts after 7 s without a bite.
- **Catches** are announced with name, weight and bucket count. **Full bucket:** the toon leaves the pier, runs to the Fisherman and
  presses the sell window's OK, for both the FISH mode and fishing tasks.
- Verified by replaying the game's frame-by-frame bob flight in tests; not on a device. The one assumption to watch is predicting the
  shadow's position by stepping its swim interval; if that fails it aims at the current position.

## Fixes from the fishing and grinding logs

- **Stuck on the pier:** every probe ray started inside the pier's own barrier, so the navigator saw walls all round and spun in place for
  good. Hits closer than 0.5 m are ignored, and after 1.5 s boxed in it walks at the target anyway.
- **Circling through tunnels:** zone ids were the street's visibility sections (1105, 1122 ...), so one street looked like a dozen and the
  search went back to the playground to reach the street it was on. Zones are now the street branch; the saved map is started fresh.
- **"arrived" repeating many times a second** next to a Cog: the bot now walks up to 1.2 m and waits for the battle, giving up on that Cog
  after 8 s.
- **Last cast thrown away:** it no longer leaves the pier while a line is in the water.
