# Harmonious DryDock: every feature, page by page

The [front page](../README.md) is the tour. This is the full list, in the sidebar's order. The [user guide](../dist/Harmonious%20Save%20Editor%20Guide.html) has the same with screenshots.

## The sections

The sidebar groups the sections the way you'd use them: getting around and your fleet; what you carry and ride; where things are kept; progress and settings; and tools.

### Overview

Your traveller at a glance.

- **Traveller cards**: your portrait (pick one of your screenshots or any image), current ship, multi-tool and location, with portal glyphs and galactic address.
- **Journey**: discoveries and the milestones the game counts.
- **Build parts**: every part placed in the save (corvettes, planet bases, space stations, freighter) and the total, so you can check before loading a big build.
- **Save name** as it appears in the game's load menu.
- **Garage** (click to open): every corvette, starship and multi-tool in this save, grouped, each with its picture, class and whether it's the one you're using. Click one to edit it.
- **Quick fixes** (click to open) for every inventory in the save at once: **Repair all technology**, **Recharge all technology** and **Fill every stack**, plus units, nanites and quicksilver with +1M, +100M and Max buttons.

### Shipwright

Corvette build tools.

- **Manage**, beside the corvette's name: rename it, save or apply a profile, put it in the Dock Yard, or **Workbench** to open it on Starships for everything else (class, stats, inventories, colours, seed).
- **Tune up** puts a corvette's parts in the order the game reads them, so performance parts aren't listed too late and lose stats. The order follows TAZmd's documented priority list; the camera cockpit, boarding cockpit and beam-up bay stay where they are. The gear beside Tune up lets you set your own order of groups (arrows or drag); **Standard order** puts TAZmd's back.
- **Health check** for each build: no cockpit, no landing bay, a beam-up bay scaled too small to work, parts out of order, or parts stacked exactly on top of an identical part (with a one-click fix).
- **Parts that make sounds**, under the health check, read from your own game files: parts that hum or loop all the time and parts that sound when they move or open, loudest first. **Loud** parts (the space station's Condensed Stellar Ice, cube and gyroscope) carry 10,000 m, all over the ship. **Show them** lists just those parts.
- **Size and handling**: the build's size, the parts that stick out on their own and stretch it (corvettes turn slower the bigger they are; parts have no weight), and stat parts past the first three of each kind that only add size. An estimate from the game's numbers.
- **Frame cost**: which kinds of part are heaviest to draw (triangles, from your game files), for frame rate and loading.
- **Speed modules** and **Optimise** (from flight tests on three corvettes): one click moves anything touching a Flight Control module that shouldn't (another Flight Control module or a Launch Thruster, which made corvettes lose control on long turns), raises installed Pulse Engine and Launch Thruster upgrades to their best class (untick **Optimise raises the class too** to keep them and their rolls) and supercharges the speed modules up to the boost limit (past it, corvettes flipped under boost). The corvette's own modules come from its parts and the game makes them again at every load, so Build check lists which part gives each one and which parts would give a better class. Offending modules wear red lightning on the technology grid. **Revert**, beside Optimise, puts the grid back as it was before; **Save this corvette for the developer** (under Get LiveLink in Shipwright's LiveLink box) makes a zip of the corvette and what Build check found, to send in Discord; **Make test copies…** and a flight log for your own tests.
- Build check is short: problems in full, everything else one line each, details on a click.
- **Quiet parts mod**: **Quiet them in the game…** turns a part's sound off or keeps it to close range (15 m), as a small mod DryDock makes from your own game files in the game's `MODS` folder. It changes that object everywhere in your game (the real space crystals too), only for you, from the next start; the game shows its mod warning while loading. **Remove the mod** undoes it, and after a game update DryDock offers to make it again. Share your settings with your crew as a code; they paste it in and their DryDock makes the same mod.
- **Copy and paste builds**: copy all parts or just the build, and paste a build from TAZ's tools, another corvette or a file. Pasting replaces only the parts; the corvette keeps its name, class and owner.
- **Save to a file** and **Save as…** for builds.
- **Load from a .blend…** reads a Charon Forge corvette file straight from Blender (see [Blender](#blender-renders-livelink-posing-and-3d-prints)).
- **Add corvette** creates a new corvette in an empty ship slot with a starter build.
- **LiveLink** from Blender: save your `.blend` and the corvette updates in your save.

### LiveLink

Everything to do with Blender, on one page (desktop app).

- **Setup**: whether Blender, the LiveLink add-on (and its version) and Charon Forge are found, with first-time steps.
- **What's linked**: every corvette and base with the `.blend` it was built from. Turn LiveLink on or off, **Open in Blender**, or choose another file.
- **Activity**: each build Blender sent, and what happened to it.
- **3D prints**: every miniature and ship print you've exported, as a turning grey preview with its size in mm. Show it in its folder or delete it.
- **From Blender**: your rendered pose pictures, 3D poses and corvettes sent in 3D.
- **In Blender**: what each panel of the add-on does.

### Mods

DryDock's game mods in one place (desktop app). They're made from your own game files, go in the game's `MODS` folder and change only your game, from its next start. A list on the left shows each mod, what it's doing and whether it's on; the one you pick fills the right side.

- **Harmonious Lens** (camera): look all the way up and down on foot, free look all the way round the starship, photo mode without its distance limit, a free camera for filming (the build camera, while the game keeps running), a steady follow camera for recording, a third-person turn speed slider (30–100 %, or type a number), how far the starship's free look turns (90–180°), how far back the camera sits behind corvettes and behind other starships (two sliders, up to 250 %), and hiding the mouse dot in the middle of the screen.
- **Silent Meditation** (quiet parts): the parts it turns off or keeps to close range, with Change… and a link to Shipwright's Build check.
- **Path of Light** (flashlight): your flashlight's colour (swatches or any colour), brightness (50-300%), beam width (60-180%), and on in daylight too.
- **Way of Motion** (gestures): every animation on your traveller's skeleton (537 of them: sitting, lounging, chatting, cheering, flying poses…), searchable and shown playing on your own traveller. Your gestures sit under the picture, one row each with its pose icon. Tick the ones you want, name them, drag them into order, set **Loop** for the ones that should play until you move, and **Save changes**: they join the Gestures row, each with a picture of your traveller in the pose as its icon. Other players already have every one of these animations, so they should see you play them.
- **Your mods folder**: the other mods in it (a clash with another camera mod is pointed out), **Turn off all DryDock mods** and **Turn them back on**.

### Coordinates

Find a place by its portal glyphs or galactic address, see what your save knows about it, and warp there.

- **You are here**: your current system, galaxy, portal glyphs and galactic address. **Start from here** copies it into the destination.
- **Destination**: type or click portal glyphs, or enter a galactic address. Both stay in step.
- **Nicknames**: give any system or planet a name of your own, shown only in the editor. It doesn't rename it in the game; for that, rename it in the game and upload it.
- **Names players gave**: a system or planet renamed by you or another traveller shows that name, with the game's own name beside it.
- **System prediction**: the system's name, region, star colour and planets, worked out from the address.
- **What your save knows**: the system and planet names you've discovered, biomes from your discovery records, and your bases there.
- **Biome odds**: the chances of each biome for every planet, from the game's own table, by star colour and galaxy type (lush, harsh, empty or normal). The bodies the game adds after a system's regular planets use their own odds.
- **Place card**: a picture of the destination's glyphs and details to share (**Save card**, **Copy card**, **Copy as text**).
- **Favourite places**: star a base, space station, settlement or system (here or on the Bases page) and it's kept outside your saves. **Go here** loads its glyphs, ready to warp. Export and import to share a list.
- **Warp here** asks how you arrive: in your ship, aboard your freighter, or on foot at a base in the system (yours or one you've visited). A favourite base goes straight there. **Places here** lists every base and station in the system once, with a star and **Arrive here**.
- **You are here** shows the planet you're on as a small turning globe in its biome's colours, with its moon when the save shows one.

### Dock Yard

Every ship you own, build or download, in one place, kept in `Documents\Harmonious Save Editor\Dock Yard`.

- **Pick a ship to work on it**: a ship in the open save says **Loaded, slot N** on its cover (loaded ships come first, in slot order), and the bar above the covers shows what you can do. **Edit ship** opens it on Starships (and **Edit build** opens a corvette in Shipwright); a ship that isn't in the save has **Load ship into game…**; **Details** opens its card. In the grid each card shows **Loaded, slot N** with **Edit ship**, or **Load ship into game…** (it goes into the open save; **Save to game** writes it).
- **Hangar**: fills itself. Every ship in every save you open is copied here, and a ship you replace is copied before it's overwritten, so nothing is lost. Each ship has one card with its versions stacked inside, newest first. A new version is kept only when the ship itself changes (its build, model, name, class, colours or installed tech), not when fuel, charge or cargo do. Copies that only differ in those can be moved to Deleted in one click.
- **Compare versions** on a ship's card: what changed between any two versions (details, stats, technology added, removed, moved or supercharged, boost against the limit, and a corvette's parts added, removed or moved).
- **Ship storage**: ships you keep on purpose. **Import files** (`.json`, `.txt`, TAZ's `.nmsship` and `.so`, Base Building App `.nmsprefab`) or **Add this save's ships**.
- **Favourites**: ships you star, from anywhere in the Dock Yard.
- **Linked folders**: point the Dock Yard at folders where you already keep ship files. They show up here without being moved or changed. In **Manage folders**, paste a folder's path and press **Add path**, or use **Browse…** (pressing **Add path** with an empty box opens Browse too).
- **Ships from other editors**: Goatfungus's `.sh0` ships work like any ship file. The first visit asks whether to look for them (also **Manage folders** › **Find old ship files…**): it searches your own folders by file name only and offers to link the folders it finds. Its `.wp0` multi-tools come back through **Add a multi-tool** › **Copy one of mine** (Choose a file… or Look on this PC).
- **Ship cards** with tags, notes and a link to where you found the ship. **Get art from the link** pulls the artwork, author and description from a listing.
- **Load ship into game…** drops a ship or corvette into an empty slot or replaces one. Corvettes bring their build. A build on its own goes onto one of your corvettes, and a `.so` gives a corvette its tech and class while it keeps its build.
- **Send to Blender** on a starship's card brings that version into Blender as a backdrop behind your traveller. Blender's Backdrop box also lists the newest version of each Dock Yard starship that isn't in your save.
- **Export** as `.nmsship` (the whole corvette) or `.so` (the ship entry, as TAZ's tools write it).
- **Search** names, tags and notes; filter by type and tag.
- **Delete** a ship from its card's trash button, the Cover Flow bar, or several at once with the box in each card's corner (or **Select to delete**). Files move to a Deleted folder, so they can always be brought back, and the page stays where you were.

### Traveller

Your exosuit's technology and cargo, laid out as in the game. Everything in [Inventories](#inventories) works here, including supercharged slots.

**Your traveller** sits at the top: your character in 3D, built from your save and your game files, with exactly the parts you wear, in the game's own textures painted in your colours and markings. It turns when you point at it or drag it. The first time takes a little while; after that it's kept on your PC and appears straight away. **Export for Blender (.glb)** saves it with its skeleton, ready to pose (drag it into Blender with the LiveLink add-on installed, which sets it up for posing; without the add-on, tick Disable Bone Shape in the import options), or press **Import my traveller** in Blender's LiveLink panel (see [Blender](#blender-renders-livelink-posing-and-3d-prints)).

- **Share** copies your traveller's look as a short code (`HDT1:`…) to paste into Discord, with a picture to post beside it. **Post to the gallery** puts your traveller on the [traveller gallery](https://harmonious-travellers.netlify.app/gallery.html) with DryDock's picture of them, and gives you a private link (**Manage my gallery card**) to rename it, change the credit or picture, or remove it.
- **Shared travellers**: the whole gallery (**Gallery** tab, with a search) and your own list of travellers (**My list**, codes pasted from Discord). Each is built from your own game files; **Add to Blender** puts it into the scene you have open, **Export for Blender (.glb)** saves it, and a traveller from your list can be posted to the gallery with a **Shared by** credit.
- **No DryDock?** The [share-code page](https://harmonious-travellers.netlify.app/) reads the code from a save in the browser (nothing is uploaded) and can post it to the gallery.

### Starships

Every ship you own.

- **Cover Flow** of your ships (scroll, drag or use the arrow keys) or a **Grid**: each ship's 3D model from your game's files, which spins when you point at it and turns when you drag it. **Change picture** drops in an image or one of your screenshots, and **Choose parts** picks the hull, wings and other options the model shows.
- **Corvettes** show as a hologram of their build, each part a block at its real size coloured by type, with a key under the covers. With Blender and Charon Forge you get real renders instead: **Render corvettes** or **Render with Blender**, and front, side, back and top views under the covers.
- **Name, type** (hauler, explorer, shuttle, fighter, exotic, living ship, solar, interceptor, corvette and the special ships), **class**, **seed** and **use old colours**.
- **Base stats**: damage, shields, hyperdrive and maneuverability, plus ship health and shield.
- **Ship slots** at the top: drag ships into a new order (corvette builds, colours and your current ship move with them), **Close the gaps**, and fixes for problems such as a build that points at the wrong slot.
- **Add a ship**: a ship you build from chosen parts (fighter, hauler, explorer, shuttle or solar: pick the body, engines and wings, a finish and colours, with the ship turning in 3D; needs the game files), a new corvette, or a copy of one of your ships with its colours and build. A built fighter, hauler, explorer, shuttle or solar ship also has **Parts and colours** on its page.
- **Archived ships**: see the ships the game keeps in its archive, **Restore** one into a slot, or **Archive a ship**.
- **Versions in the Dock Yard** opens the ship's card in the Hangar, with every version kept.
- **To the Dock Yard…** asks whether to **Keep a copy** (the ship stays in your game) or **Move it** (it's stored in Ship storage and its slot is emptied; not for the ship you're flying).
- **Profiles**, **Export** (`.json`, `.nmsship`, `.so`), **Import** and **Delete ship**, as for multi-tools.

### Multi-tools

Every multi-tool you own.

- **Name, type** (standard, royal, sentinel, atlas, staff and more), **class** and **seed** (with **Generate** for a new look).
- **Base stats**: damage, mining and scanning.
- **Profiles**: **Save as profile** keeps a loadout as a file; **Apply a profile** puts it on another multi-tool. Share a profile by sending the file.
- **Export** a `.json` backup and **Import** it again; **Delete multi-tool** (works even when all six slots are full: the slot is left empty, the way the game leaves one).
- **Add a multi-tool** (a copy of one you own into an empty slot; then change its type, seed and class) and **Choose parts** for the cover model.

### Freighter

Your capital ship and its fleet.

- **Name, type, class and seed** of the freighter, and its base stats (hyperdrive and fleet coordination).
- **Inventories**: technology and cargo.
- **Frigates**: each one's name, type, class, expeditions and damage, its stats and its traits. **Repair every frigate** at once.

### Exocraft

Cargo and technology for each exocraft you've summoned, with a model of each. **Add exocraft** learns the geobay blueprints for the ones you don't have yet.

### Companions

Your creature companions.

- **A picture of each one**: the desktop app draws each companion's real model from your game files, with the head, wings, tail and other parts it was born with. The model also shows beside its name in the list. **Change picture** uses a screenshot or any image instead.
- **Name, size, trust, temperament and mood**, as sliders.
- **Fed, happy and fully trusting** in one click.
- **Creature battles**: change a companion's type (greyed out for species the game fixes, such as robots, which are always Mechanical) and set its health, agility and combat effectiveness classes, or make them all S class.
- **Add a companion** to an empty slot.
- **Export** saves a companion (with its accessories) as a `.pet.json` file to keep or share; **Import a companion…** puts one into an empty slot or over another.

### Holograms

Make a picture card of your traveller: your posed picture (or 3D pose) from Blender, a space or plain background, your ship and multi-tool, portal glyphs and your name. Drag and resize anything on the card, turn 3D models to any angle, then **Save picture** or **Copy picture**.
### Bases

Your bases and settlements.

- **Bases**: name, place and parts. **Copy parts** and **Paste parts** between bases, **Add a prefab** from the Base Building App, **Load from a .blend…** from NMS Base Builder, and **Delete base**. LiveLink works for bases too.
- **Settlements**: an **Owned** and a **Visited** tab. For settlements you run: name, stats (population, happiness, production, upkeep, sentinels, debt, alerts and bug attacks), perks (**Remove the negative perks**), and **Clear debt, alerts and bug attacks**. Settlements you've only visited belong to other players and are shown read-only.

### Storage

Base storage containers and the other standalone inventories in the save, each with the full set of [inventory tools](#inventories).

### Cargo

Every stack in every inventory, in one place.

- **Find** where an item is, across exosuit, ships, freighter, exocraft and storage.
- **Gather** one item into a single inventory.
- **Consolidate**: tidy partial stacks into one inventory. You see the plan (what moves where) before anything happens. Special lockers are left alone unless you include them.
- **Drag and drop** stacks between slots and inventories. Matching stacks are topped up first. Technology always stays in its own inventory.

### Knowledge

What your traveller has learned.

- **Technology and base parts**: the blueprints you know. **Learn…** adds one, **Learn all technology** or **Learn all base parts** adds everything your game lists, and you can forget ones you don't want.
- **Words**: alien words per race. **Learn every word, every race**.

### Rewards

Every expedition reward, past and current, plus Twitch drops and platform rewards.

- **Unlock this expedition's rewards**, single rewards, or everything at once.
- Rewards live in a separate account file, so they have their own save button. You collect them in the game on the Space Anomaly.
- **Quit the game before saving rewards.** The game reads them only when it starts and writes its own copy back when it saves. The editor notices if the game takes rewards back and tells you why.
- Platform rewards (a Switch pre-order, The Game Awards) are checked against the store you play on, and the game removes them on PC, so **Unlock all rewards** leaves them alone.
- Some unlocked rewards from older expeditions, eggs and multi-tools in particular, may not claim even with free slots. That's the game, not the save: the editor's empty slots are the same as the game's own.

### Standing

Your reputation with each race and guild, and the journey milestones the game counts. **Max every standing** in one click, or set each one, with the game's rank names shown.

### Difficulty

The game's difficulty settings, the same ones as its options menu, including those it only lets you pick when starting a new game. **Make everything easy** and **Back to normal** set them all at once.

### Item names

Where item names, icons and descriptions come from.

- **Build item library** reads your game's own files and keeps the names and icons on your PC. It rebuilds itself after a game update. Point it at your No Man's Sky folder if Steam doesn't find it.
- Goatfungus's `NMSSaveEditor.jar` works as a fallback until your library is built: the app can search your PC for it.

### Raw data

Every value in the save, translated from the game's short keys (the original key is shown beside each one). Search keys and values, edit any value, and **Export JSON** or **Import JSON**.

## Things that work everywhere

### Inventories

Every inventory grid (exosuit, ships, multi-tools, freighter, exocraft, storage) has the same tools:

- **Technology / Cargo / Both** switch, laid out as the game shows them, with item icons, names and amounts.
- **Add an item**: click an empty slot, type part of its name (Carbon, Orbital Exocraft Materialiser…) and press Enter or click a result. It goes in as a full stack, sized like the game sizes that inventory. Cargo takes anything; a technology grid only offers technology that fits it (exosuit, multi-tool, freighter, each kind of ship and exocraft), with **Show all technology** to lift that. **Add by item ID** is there too.
- **Click a filled slot** to see the item, change its amount, fill the stack, replace it or remove it.
- **Right-click any slot** for a menu: fill or recharge, repair, copy, duplicate, supercharge, move to another inventory, remove; paste or add on empty slots, unlock on locked ones. Right-click inside a selection to act on all of it.
- **Drag and drop** stacks; drag a box across empty slots to select several and move them together.
- **Unlock all slots**, **Fill stacks**, **Repair**, and **Size and class** to resize an inventory or change its class.
- **Supercharge slots** on exosuit, starship, multi-tool, freighter and exocraft technology.

Each page's own buttons (**Add a ship**, **Add a multi-tool**, **Render corvettes**, **Add a companion**…) sit in a row just above what they work on, on the left; on pages with covers the **Cover Flow / Grid** switch is on the right of the same row.

### Turntable clips

**Turntable clip** on every ship, multi-tool and exocraft page, in the gear of the traveller, freighter and exocraft pictures, and on Dock Yard cards: a spinning clip to post in Discord, as a video (MP4) or a GIF, with the name, the cover's space background and a watermark (patrons can take it off). With the game files it's the real model in its own colours. Saved to Exports.

### Backups

Every **Save to game** backs up the files it replaces. **Backups** (the clock-arrow button at the bottom of the sidebar, or under a slot in the save list) lists the slot's backups newest first, with when each was saved, its name, where you were and the play time. **Open it** shows a backup in DryDock without writing anything; **Put it back** writes it to the game, backing up what's there first.

### Your own sidebar

The customise button at the bottom of the sidebar (lines with a pencil) lets you drag pages up and down or into another group, move groups with their arrows, and hide pages you never use with the eye. Hidden pages still turn up in **Find anything**. **Reset to default** puts it back. The layout is kept between sessions, and pages added in later updates show up in their usual group.

### Find

Press **Ctrl+K** (or use the box at the top of the sidebar) to jump to any ship, base, frigate, companion, setting or item in your inventories.

### Look

A dark mode and a light mode (the theme button at the bottom of the sidebar), and a "?" beside anything that has more to say. Cards that fold (Parts on Shipwright, Quick fixes, Favourite places…) start closed and stay the way you leave them, even next time.

### Settings

The gear at the bottom of the sidebar: where Blender is, and whether new corvettes are rendered automatically.

## Blender: renders, LiveLink, posing and 3D prints

These need [Blender](https://www.blender.org) (4.2 or newer). Corvettes need [Charon Forge](https://github.com/xX-Charon-Xx/charon_forge), and bases NMS Base Builder. The app finds them on your PC and never includes anything from them. The LiveLink page in the app shows what's set up.

- **The add-on**: press **Get LiveLink** (LiveLink page, About, Traveller or Shipwright), then **Install it in Blender for me** (close Blender first): DryDock installs it in your Blender and switches it on. The file is saved in Exports too, to install yourself (Edit > Preferences > Add-ons > Install from Disk). Its panels are in the 3D view's sidebar, tab **LiveLink**. Blender keeps the add-on you installed, so when a new one comes out, install it again over the old one.
- **LiveLink**: turn it on for a corvette or base, then every time you press Ctrl+S in Blender (or **Send now**), the build goes into your save. The app backs up the save each time. Each `.blend` remembers which corvette or base it's for, and the editor asks before putting a build anywhere else.
- **Load from a .blend…**: on Shipwright and Bases, read a corvette or base straight from a `.blend` file, without opening Blender yourself.
- **Corvette renders**: real pictures of your corvettes, made by your Blender in the background and kept so a build is only rendered once. Turn on automatic renders in Settings and new corvettes get a picture a few seconds after a save opens.
- **Posing your traveller**: **Import my traveller** brings in your character with a skeleton. In Pose Mode, click a part of the body to turn it, or turn on **Move hands and feet** to drag a hand or foot and let the arm or leg follow. Joints and fingers bend the way a person's do, on every race. Pick a ready-made pose (hero, salute, waving, pointing, sitting, sitting cross-legged and more) or save and share your own, and put a multi-tool in your hand.
- **Lighting and pictures**: ten ready-made lightings (Studio, Hero, Sunset, Space, Daylight, Neon, Campfire and more) and a shadow on a see-through floor, a backdrop from any `.blend` (a corvette, a base…) or one of your starships, your freighter (the outside) or your frigates, Quick or Best quality, then **Render a picture** saves a PNG to your Exports folder. **Send the pose to DryDock (3D)** sends it to the Holograms page in 3D.
- **Starship colours**: repaint a starship in Blender with the game's own swatches for that ship, then **Send colours to DryDock (for the game)** to put the same colours on the ship in your save.
- **3D prints**: your posed traveller as a miniature, heroic figure, action figure or collector's figure, or a corvette on a flight stand, as one solid STL sized in mm and ready for your slicer. **Preview** stands the print beside your model first, so you can check it without a printer.
- **Landing gear** on starships brought into Blender: Down / Up, the way the game moves it (the game's own clips, on the parts that move).
- Race heads (Gek, Vy'keen, Korvax) turn with every ready-made or saved pose.

## The browser version

`dist/nms-save-editor.html` is the same editor as a single web page for Chrome or Edge. It edits saves but can't do the parts that need your PC: the Dock Yard, renders, LiveLink and reading your game files (it can use Goatfungus's jar for item names instead).

- **Folder mode**: choose `%APPDATA%\HelloGames\NMS` or the `st_…` folder inside it. Chrome blocks AppData for web pages, so you may need to copy the folder somewhere else first, which is why the desktop app is the easier option. Saving copies the current pair into `_editor_backups\<timestamp>_saveN\` first.
- **File mode**: drop both files (`saveN.hg` and `mf_saveN.hg`); the edited pair downloads and you copy it back.

