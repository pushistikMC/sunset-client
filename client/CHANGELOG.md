# Changelog

What changed in each Sunset release, one `## <version>` section each, newest first. The release scripts copy the
section of the version they build into the signed manifest, and the launcher shows it on Overview.

- Sections: `### New`, `### Changed`, `### Fixed`, `### Removed`.
- One short line per change (`- ...`); the GitHub release notes keep the long form.
- An important change is written in bold (`- **...**`): the launcher highlights it.
- `## Unreleased` holds what reached main after the last release was built; it becomes the next version's section.

## Unreleased

### Changed
- **Streamer Mode tells players from NPCs and tab-list fillers: names and lines such as "Shop" or "Ping: 23ms" no longer turn into "Player 7" everywhere. Players confirmed by their ids and skins, and listed entries it can't confirm, stay hidden; players the chat names (another server's chat, someone not on the list) are hidden too. The Debug Report says how it judged the list (by vs.)**
- Kill Aura's and Scaffold's presets hold their settings: while one is picked, the settings it sets are hidden in the menu, and changing one another way (`.set`, a plugin, an older profile) switches the Preset to Custom, keeps your value and says so in the chat (by vs.)

## 2.1.2

### Fixed
- **Windows: the launcher opens on every PC. 2.1.1's read its shaders from the PC that built it, so it only opened there (reported by KRAMMC and poet)**

## 2.1.1

### Fixed
- **Windows: the launcher opens on PCs where a double click did nothing. When its window can't be drawn with DirectComposition it starts again without it (and remembers); if the window still can't open, a box says why and `launcher.log` in its data folder has the details (by vs.)**
- Dashboard search: settings match only at the start of one of their words, so "hand view" no longer lists HUD's Food preview (by vs.)

### Changed
- Dashboard: Fold all sits on the search box's row instead of a line of its own (by vs.)

## 2.1.0

### New
- **Baritone ships in the prebuilt (experimental)**: the companion (`sunset_baritone`) and its engine come with Sunset, so `#goto`, `.b goto` and `.b mine` work without installing anything; not yet tested much on Windows
- `.excavate <x1> <y1> <z1> <x2> <y2> <z2>`: digs out every block in a box (up to 64 a side) with what you hold, from the top down, walking up to what it can't reach and coming down into the pit; blocks over a drop, under sand or gravel outside the box or beside lava or water are left and counted. `.excavate stop` or a movement key stops it, an open screen only holds it
- `.highway <width> [height] [length] [rails] [nofloor]`: digs a straight tunnel the way you face (1 to 5 wide, 2 to 5 high), fills holes in its floor with blocks from your hotbar and walks on, a block at a time; lava or water in the way ends it. `.highway stop` or a movement key stops it, an open screen only holds it
- `.mine <block> [count]`: walks to the nearest uncovered blocks of a kind within 32 blocks (`diamond`, `iron`, `log`, or a block's id), breaks them with what you hold and picks up what falls; no tunnelling. `.mine stop` or a movement key stops it, an open screen only holds it
- `.follow <player> [blocks]`: walks after a player in sight on `.goto`'s walker and stays 3 blocks from them (or the number you give); `.follow stop` or a movement key stops it, an open screen only holds it
- HUD layout editor: with the chat open, the wheel over an element's frame sets its size too (up grows it, down shrinks it); over anything else the chat scrolls as before
- HUD layout editor: the server's scoreboard sidebar has a size too (the handle at its frame's corner, or the wheel)
- **Entity Control drives and flies saddled mounts too** (horse, donkey, mule, camel, a pig or strider you steer with its rod, a harnessed happy ghast): Speed, Fly and Anti fly kick as for boats, with the mount's own step height. Two new switches, Boats and Mounts
- Effects: Hide behind blocks covers Weather and Trails too (snow, rain, fireflies, embers and trail marks no longer show through walls), and trail marks fade with distance like the rest
- **The launcher updates itself: when a release has a newer launcher, it downloads it, checks its signature as it does Sunset's files, puts it in place and restarts. 2.1.0 is the last launcher you download by hand**
- **Bed Breaker (World): breaks the nearest bed in reach that is not yours, mining through what covers it (or digging the bed through its cover); spares the bed beside you when it comes on**
- Profiles: `.profile copy <name>` puts a profile's text on the clipboard and `.profile paste <name>` keeps the one on it (to pass a config through Discord); `.profile import` alone opens your system's file chooser, where you pick one .profile file or several (a name that is taken keeps both); with a name, a taken one asks whether to keep both or replace
- **HUD layout editor: each of Sunset's elements (watermark, module list, coordinates, FPS, speed, facing, totems, compass, Target HUD) has a size: with the chat open, drag the handle at the corner of its frame; a right click puts its size and place back. Text is drawn at the new size, not stretched, so it stays sharp**
- HUD layout editor: the Armor HUD, Shield status, the Murderer list, Auto Spear's damage indicator and Anti Vanish's Horizon HUD have a size too (the same handle)
- Effects: Kill effect (a burst or a pillar of light where what you hit dies), Crit sparks, Break bursts (chips off a block as it breaks) and Target aura (a ring or two lights round what you last hit), each with its own switch
- Effects > Hide behind blocks (on by default): effects no longer show through walls, and they fade with distance
- Fake Lag > Mode Repel: a hit on a target that is still red from the last one waits until it can be hurt again
- Fake Lag > Mode Hold has Breadcrumbs (the way you went while it holds) and Direction Bi-directional (what the server sends waits too)
- Fast Place > Speed goes to 9: speeds 6 to 9 place 30, 40, 60 and 80 blocks a second, more than one a tick (Anticheat Grim stays at one a tick)
- Fast Use > Uses per tick (1 to 4, with Cooldown 0)
- HUD > No auto pause: the pause menu stays shut when the game window loses focus (asked by Martin)
- **Typing `.` in the chat lists Sunset's commands, then each argument's choices as you type (modules, settings and their values, profiles, players...): Tab completes, Up/Down choose, Escape hides, as for / commands (by vs.)**
- ClickGUI > Style has a third menu, Sidebar: tabs down the side, modules in groups, each module a card (PR #48 by Ace)
- Villager Roller, Sign Historian and Use Tracker; Speed > Mode Grim collide; Base Finder > Reasons
- Gooning (Client, off by default): a joke that times your session in chat, on your screen only
- **HUD > Smooth text (on by default): Sunset's text is spaced as its font spaces it, each letter drawn at the nearest quarter of a pixel, instead of every letter snapped to a whole pixel with its width rounded; turn it off for the old, harder look. Minecraft's font is unchanged**
- Debug Report has a Settings file section: the folder your settings are kept in, how they were read at this launch and how the saves since went (for settings that come back reset)
- Debug Report has a Trigger Bot section: of the ticks it ran since it was turned on, how many had something under the crosshair, how many of those hit, and what held each of the others (the cooldown, an item in use, Anti bot, Miss chance...), to compare two players' fights
- **Profiles menu (the Profiles row) has an Import tab: the .profile files in the imports folder, one click each; a name that is taken asks whether to keep both or replace; Paste a profile keeps the one on the clipboard. No command needed**
- **Drop .profile files on the game's window while the click GUI is open: the Profiles menu opens and keeps them (a name that is taken asks there)**
- **Launcher > Profiles has Import: pick .profile files, drop them on the page, or open one with the launcher (`sunset-launcher FILE.profile`); a name that is saved already asks whether to keep both, replace or skip. `sunset-launcher import-profile FILE [keep|replace]` does it from a terminal**
- HUD > Facing axis: off, the facing reads "South" instead of "South +Z"

### Changed
- **ClickGUI Dashboard: a click on a module now shows its settings, and the switch at the end of its row turns it on or off** (a left click used to toggle it and only a right click showed its settings). *Dashboard (Legacy)* keeps the old clicks
- Dashboard: *Enabled*, over the categories, lists every module that is on, category by category; the number by each category is how many of its modules are on
- Dashboard: the arrow keys move through the modules and the categories (Page Up, Page Down, Home and End too), Space and Enter turn the module shown on or off
- Dashboard: a section of settings folds at a click on its title, which stays at the top while its settings scroll; *Fold all* shuts every section of a big module at once
- Dashboard: a search lists modules only, those found by their name first, then those found by a setting, which each row names and whose settings open at it; Enter switches only a module found by its name
- Dashboard: a slimmer module list with more rows in it, so the settings get the room; the pointer on a description that was cut short shows all of it
- **ClickGUI > Fit to screen (on by default): the menu is drawn smaller, when it has to be, until the panels keep their Panel width in one row (the Dashboard: its full width), so module and setting names are no longer cut short at the default GUI scale. Never smaller than two screen pixels to a unit; off, the panels get narrower instead, as before**
- The menu's search no longer lists Client > Modules for another module's name (its switch there read as that module being on), and a module found only by a word of its description is listed only when nothing is found by a name or a setting
- The search box has a cross that empties it; the hint over the menu keeps the clicks while you search, and the Dashboard shows the same hints
- A Bind row keeps its name while it waits for a key; no typing caret shows in the search box then, or while the Profiles menu is open
- Opening a module's settings in its panel scrolls the panel so they are in view
- Block and item pickers: Clear turns into Undo until something is ticked again; the list reaches down to the buttons; icons sit on a lighter tile; Xray's Simple list is A to Z
- Dashboard: a module's description takes two lines; a search says each module's category; the picked module's bar is the panels' light one (orange is for what is on); its switch is the size of a setting's
- Profiles menu: the same height on every tab; says which profile is in use; "Paste from clipboard"; the HUD says "Profile: Default", not Custom, on a fresh install's settings
- ClickGUI, first fixes from a fresh look at every screen: the Dashboard marks the chosen module with a bar in the accent colour and says what its number counts ("27 modules", "2 found"); list pickers have tick boxes and a plain "11 of 16 chosen" line; the settings window no longer puts a "Bind" heading over its Bind row; switches that are off have a knob you can see; text on orange buttons has no smudged shadow
- ClickGUI, more from that look: a module's description shows beside its row instead of over the rows under it; the settings window opens beside the panel it came from, has the module's switch in its title and is solid in Grey; a panel's number says what it counts ("3 on", "2 found"); a number shows its unit after it ("150 ms", "40%"); a list setting says how many it holds ("11 blocks"); list pickers have Clear; the search box and the switches are the same everywhere; scrolling lists have a marker on a track and fade where there is more
- ClickGUI, a second fresh look: the hint line says what the keys do now (searching, choosing a bind, or neither); every panel shows its count ("0 on"); a search that finds nothing says so; a bind being chosen shows "Press a key" in full; the settings window has an edge, shows its whole description and fades at its foot, as long panels do; a list's count matches its picker ("11 of 16"); pickers tick what is chosen and never cut a row; the Dashboard counts what is on ("27 modules, 3 on"); one close cross in every window; the Profiles menu's tabs are filled when shown
- Target HUD is a module of its own (Render) instead of a switch in HUD: its switch, mode and place carry over, and it shows with HUD off too
- **Blink is now Fake Lag's Hold mode: your Blink key, switch and Max ticks carry over, and `.t blink` still works**
- HUD's position, x and y settings are no longer rows in the menus: open the chat and drag an element (right click puts it back); saved layouts stay as they are
- **Sunset runs on Horizon main of 23 Nov 2026 (`2e7d2c6`, through Sunset's Horizon fork `9defaa0`) and horizon-launcher 0.2.108 (by vs.)**
- **Plugins must be pinned to Horizon `9defaa0`; plugins made for 2.0 need that pin (and new targets for their own hooks on split game functions)**
- The launcher downloads the stock horizon-launcher from Sunset's own release, as Horizon's GitHub repository is gone
- **Crystal Aura is rewritten: one sequence at a time on the nearest enemy (obsidian, crystal, hit, again), bases scored by damage, knockback direction, turn and distance, silent look turning up to 90 degrees a tick (by vs.)**
- Crystal Aura: Break mode (Attack, Swap attack, Manual), randomised delays in ms, target and self prediction, and boxes for the target, the base and the next candidates
- Crystal Aura and Anchor Aura target players missing from the player list, wait for Scaffold only while it places, and say why nothing starts (by vs.)
- HUD > List color mode starts as Static (gradient off), in the same order as Watermark color mode
- Launcher: the Horizon import offer wraps and can be put off; pages follow a maximised or fullscreen window (by vs.)

### Fixed
- **BlockIn, Self Trap, Auto Trap and the other modules that place blocks sent every place twice with Packet Order on (the default), and at one block a tick took twice as long to finish.** A spot is left alone again until the server has had time to answer (lost when Sunset moved to the .hmod format, so in 2.0.0 too)
- **The Compass, Shield status, Armor HUD, Target HUD and Scaffold's block counter vanished while the chat was open, so the HUD layout editor (the chat's) could not move or size them.** They stay on screen with the chat open now and take a frame like the rest
- **Entity Control's Anti fly kick could fail on a server that handled several of your ticks at once (a low frame rate, a jittery connection): the one-tick sink went unseen and the vehicle was kicked for floating.** The sink now lasts three ticks and the height is given back after it, so a hovering boat or mount also no longer drifts down
- `.goto` says "Arrived." (or why it stopped) in the chat under its command: it was a toast, which Notifications off (the default) never showed
- **Crystal Aura, Anchor Aura, Key Throw, Fast Use's Throwables and Anti Hunger's Ground no longer stand still for the rest of the session once you have dug at a block by hand**
- **Settings no longer come back reset at every launch: 2.0.0 never read its settings file when it started, so each launch began from the defaults (friends and binds too). The file itself was kept, so your last settings load again after the update (reported by pressure)**
- Sunset Presence's first-launch notice is shown once, not at every launch, and Xray > Show placed blocks remembers a world's placed blocks between launches (neither was ever kept)
- A settings save that can't replace the file safely is written in place, and says so once instead of at every change
- Hand View: a blocking sword no longer jumps between two poses on a 1.8 server (the game's own block while the block is held, Hand View's before it and between hits): it is Hand View's block all the way, whatever the Block animation (reported by vs.)
- No Render > Hide titles no longer lets a title flash for a moment when it arrives: it is not drawn at all (reported by pressure)
- Auto Fish, Anti AFK, Spam, Auto Shearer, Auto Nametag, Auto Breed, Auto Mount, Flamethrower, Liquid Filler and Spawn Proofer keep working with chat or a server's Esc menu open; Base Finder, Spawner Alerts, Sign Historian and Use Tracker behind any screen
- Packet Order (Client, on by default) is back: 2.0 had lost it, so actions made after the tick's move packet went out late (Grim's Post check). With it on, the look Sunset sends for a player standing still goes before the tick's end, not after it
- The launcher's Plugins tab builds again on a Horizon base it set up from Sunset's package (by vs.)
- Trajectories shows every loaded crossbow projectile at its Multishot angle, including all eleven arrows from Multishot V (PR #46 by Rust)
- **New installs work again: the launcher sets up Horizon from Sunset's signed package, never from Horizon's releases (Horizon deleted them)**
- Cancel stops Install while it prepares Minecraft's files, and the next Install prepares them again
- Install and Repair prepare Minecraft's files again when an earlier prepare stopped half way ("is not prepared yet" at Play) (by vs.)
- Minecraft's download from Mojang is tried again when the connection drops, and its errors no longer repeat the file counter (by vs.)
- Offline play works before the first signed-in Play ("cannot acquire launcher cache leases") (by vs.)
- When the game crashes, the launcher says why (from the game's log) instead of keeping Play's last step (by vs.)
- Windows: the launcher opens without a console window (by vs.)
- Client Spoofer works again, and old Client Spoofer profiles keep to their own sessions (by vs.)
- Offhand: Auto Totem's inventory takes no other clicks, and its swap waits until the server knows you stand still (by vs.)
- Auto Clicker skips a repeat when the same action is already queued and follows Horizon's mapped buttons; Trigger Bot checks the held attack and the screen again before a queued hit (by vs.)
- Launcher: a failed sign-in reads plainly and doesn't count as played (by vs.)

## 2.0.0

### New
- **Sunset is a .hmod package for Horizon Nightly 2026-11-18 (`0b14f8a`)**
- **The Sunset launcher: sign-in, signed install, update and repair, Play, import, offline play for owners**
- **Plugins: the launcher builds them into Sunset on this computer (Plugins tab)**
- Kill Aura: 1.8 / 1.9+ version, Hit select, Velocity boost, Miss swing, Advanced rotation, Movement correction, Cooldown jitter
- Anti Void: Blink mode; Anti Vanish: HorizonSMP mode; Client Spoofer: Fake resource packs
- .relog, survival tools, auction modules, ESP villager filters, Sound Detector markers
- Effects: landing ripples and explosion shockwaves

### Fixed
- Loading a profile no longer re-applies module presets over its settings
- Settings are read before joining and never saved before they are read
- Keys Sunset holds are held as the keyboard holds them again

## 1.2.1

### Fixed
- **Sunset's text (ClickGUI, HUD, module list) draws again instead of boxes**

## 1.2.0

### New
- HUD layout editor: drag any HUD element with the chat open; right click puts it back
- HUD: Text case, Text shadow, Static, Fade, Breathe and Rainbow themes and an animated module list
- ClickGUI search: best match first, finds initials, small typos and setting names; Enter toggles the top result
- Geode Finder, Light ESP, Sound Detector and Base Finder
- Anti Vanish: spectators, invisible and unlisted players
- Inventory Manager: Slots mode, a classic 1.8 fixed-slot manager (the new default)
- Hand View: 1.9+ and 1.8 animation sets
- Speed: NCP Hop; Flight: Old NCP (both experimental)
- Trigger Bot has its own Combat version; Profiles has a Save button

### Changed
- Kill Aura: quicker hits, 1.8-style Legacy swings and NoCheatPlus reach; leaves the look to Scaffold while it places
- Scaffold: Disable with Kill Aura pauses only while Kill Aura has a target; new defaults
- Profiles and the config: exact numbers, safe writes with a backup, unknown lines skipped
- The module list stays clear of the status effect icons

### Removed
- **Burrow, Hole Filler, Auto City, Key Throw, Arrow Dodge, Hold to Eat and Target ESP (profiles with them still load)**

### Fixed
- Profiles with Fake Lag's old Range choke value load again
- Streamer Mode no longer slows down text drawing



