# <picture><source media="(prefers-color-scheme: dark)" srcset="art/klonk-mark-reverse.svg"><img src="art/klonk-mark.svg" width="40" alt=""></picture> klonk

**Desktop ambiance for macOS based on Hammerspoon utility — mechanical keystroke sounds, ambient soundscapes,
a live video ON YOUR DESKTOP, and a presenter mode that makes keyboard and mouse clicks visible.**

klonk is a Hammerspoon menu-bar item with one icon and three groups, each covering different aspects of how you want to curate your Mac's working environment. Want cool keyboard sounds? Weird keyboard sounds? How about an ambient soundtrack of the beach, city life, or favorite sci-fi while you work. And how about we paint a moving desktop on your screen that simply taps into the existing Apple screensaver videos.

Best of all, as a Hammerspoon macOS utility its easily configurable - drop in your own keyboard sounds, videos, ambient soundloops any time.

**[Try the keyboard sounds and ambient sounds in your browser](https://giantravens.github.io/klonk/previews/gallery.html)** —
pick a set and type, then layer a soundscape underneath it; no install needed.
The test page includes the complete ten-pack Mechvibes DX mechanism collection,
the earlier Cherry MX Blue/Brown and Holy Panda recordings, and every bundled
ambient sound.

---

## Video desktop

The **Live desktop** card in **Settings → Sound and motion** loops a scenic clip *behind* your desktop icons —
the desktop-window trick every live-wallpaper app uses, but with no extra app and
no login item. klonk renders the clip in an `hs.webview` pinned one level below the
icon layer (in front of the wallpaper, behind your icons), muted and looped, one
view per screen, and re-renders when your display layout changes.

Everything lives in `~/Music/Klonk/livedesktop`, and the picker scans it for
`.mp4` / `.mov` / `.m4v` — whether each entry is a file you dropped or a symlink.

**Drop your own clips.** Any H.264/HEVC clip appears as a pick. WebKit can't decode
ProRes / Animation / Sorenson, so transcode those first:

```sh
ffmpeg -i in.mov -c:v libx264 -pix_fmt yuv420p -movflags +faststart -an out.mp4
```

**Or use Apple's Aerials, zero-copy.** *Sync Apple aerials now* symlinks every
downloaded Apple **Aerial video** straight into the folder by its real name — symlinks,
not 250 MB copies, so they cost nothing and always reflect what Apple currently
ships. It scans **both** places macOS keeps them:

- the **screensaver** store (System Settings ▸ Screen Saver), and
- the per-user **wallpaper** store (System Settings ▸ Wallpaper).

> ⚠️ **Aerials only download when you *activate* one.** Scrolling past an aerial in
> the gallery downloads nothing — click to set it as your screensaver or wallpaper
> and macOS fetches the clip into one of the stores above. Then run *Sync Apple
> aerials now* and it appears in your picker. Names come from Apple's own catalogs;
> a brand-new aerial not yet catalogued shows as its raw UUID (it still plays).

**Or download a whole collection.** Activating twenty Underwater clips one at a time
is tedious, so **Settings ▸ Tools ▸ Apple Aerials** downloads a collection
(Underwater, Landscapes, Cities, Space, …) straight from Apple's CDN, using the
direct 4K SDR URLs in Apple's own catalogs. It looks before it leaps: choosing a
collection counts what is already on this Mac, asks Apple's server for each
missing clip's exact size, and checks that at least 5 GB stays free, so you see
"20 clips to download, 7.7 GB" before a byte moves. Downloads run one at a time
with curl into a hidden `.part` file, resume where they stopped (Stop, reload,
or a network drop), abort on a two-minute stall, and are renamed into place only
when the size matches Apple's. They are real files (the whole Underwater set is
about 8 GB) named like the synced links, so they sit under *Apple Aerials* in the
picker. Repeated names such as the three Palau Jellies takes become
"Palau Jellies", "Palau Jellies 2", "Palau Jellies 3". Every step logs a
`klonk aerials event=…` line to the Hammerspoon console with a failure class
(`curl-22` HTTP, `curl-28` stall, `size-mismatch`, …).

**Loop or rotate.** By default, the chosen desktop loops continuously. **Shuffle
now** picks a different clip immediately; **Change desktop** can keep looping the
selection or choose a different clip every 20, 60, or 120 minutes. Each change
fades the old clip to black, then fades the playable replacement in. Shuffle draws
from the entire merged folder, so downloaded/synced Apple Aerials and user-supplied
videos participate together. A persistent black canvas sits beneath the transparent
video view during each swap, preventing WebKit's briefly unpainted white surface
from flashing through. It does not include non-video macOS screen savers.

**Slow motion.** The **Playback speed** picker ranges from **0.75× Gentle** and **0.5×
Calm** through **0.25× Dreamy**, **0.1× Deep drift**, and **0.05× Near-still**.
Browser playback repeats source frames rather than inventing intermediate ones,
so the labels call out when the result becomes intentionally stepped: a typical
30 fps clip retains about 7.5 distinct frames per second at 0.25×, 3 at 0.1×, and
1.5 at 0.05×. A true 120 fps source remains fluid at 0.25×. Re-encoding a 30 fps
source as 120 fps only helps if the conversion uses motion interpolation to create
new frames. Speed changes apply *live* to the running wallpaper (no restart) and
are remembered.

For a fluid slow wallpaper, `tools/dreamify_video.sh` can create a pre-slowed
30 fps HEVC copy with either gentle frame blending or motion-compensated optical
flow. It probes first, predicts duration and size, and asks before encoding:

```sh
# A 15-minute excerpt becomes a one-hour 1440p loop.
tools/dreamify_video.sh --start 600 --duration 900 "/path/to/video.mp4"

# Inspect the plan without writing anything.
tools/dreamify_video.sh --dry-run "/path/to/video.mp4"
```

Play the resulting `-dreamy-4x.mp4` at **Normal** speed in Klonk.

**Compressor alternative.** Apply an HEVC preset, set the output frame rate to
30 fps and the output height to 1440, then set **General inspector ▸ Retiming ▸
Duration** to **400%**. In **Video inspector ▸ Quality ▸ Retiming quality**, use
**Good (Frame Blending)** for the soft look or **Best (Machine Learning)** on
Apple silicon for cleaner motion and occlusion handling. Disable audio and test a
short range before committing the entire clip.

**Battery-aware.** *Pause on battery* stops playback on battery power and resumes on
AC. Your pick, speed, and this toggle all persist and restore at login — klonk
launches with Hammerspoon, so there's no separate startup item.

### Backdrop reels from films

Only some shots in a film work as a moving desktop: wide, dramatic, with no one
talking to camera. Two tools find those shots and cut them into a slow,
seamless reel.

**1. Find and pick the shots — `tools/backdrop_reel.py`** (runs on futhark, next
to the media library, on the GPU). Every stage is resumable and writes into a
work directory, by default `~/.cache/klonk-backdrops/<slug>/`:

| Stage | What it does |
|---|---|
| `plan` | Probes the source and prints a manifest with predictions; writes nothing heavy |
| `proxy` | 540p SDR proxy (HDR tone-mapped), frame-accurate to the source |
| `shots` | Shot boundaries (PySceneDetect AdaptiveDetector) |
| `speech` | Dialogue detection (Silero VAD) — talking people are the anti-pattern, not people |
| `score` | Per-shot sensors (letterbox, crop-to-fill window, faces, CLIP shot scale, motion), hard rejects with reasons, a score for the rest |
| `sheet` | Review page `sheet/index.html`: thumbnails, hover previews, **Select machine picks**, **Export picks.json** |
| `pick` | Machine picks (`machine-picks.json`): survivors CLIP rates at least 50% "wide", starting after `film_start` (default 90 s, past the studio logos; set it in `meta.json` for a film whose opening shot matters) |
| `segments` | Cuts the picked shots from the 4K source and writes `segments.json` |
| `eval` | Scores the rules against hand-picked ranges (`--ranges '3:16-4:16,16:19-'`) |
| `run` | `plan` through `sheet` in order |

```sh
tools/backdrop_reel.py run "/mnt/ulfberht/media/movies/<film>.mkv" \
    --work ~/.cache/klonk-backdrops/<slug>
tools/backdrop_reel.py segments --work ~/.cache/klonk-backdrops/<slug> --budget 6
```

`--budget 6` keeps the best-scoring picks that fit a 6-minute reel on screen and puts
them back in film order. A reel does not need the whole film: 6 minutes is about 26
shots spread across the film, long enough that the loop goes unnoticed on a desktop, and
it renders about 2.7 times faster than all picks. For variety, rotate reels from several films
with **Change desktop**. `--limit N` (the N best shots) is kept for quick trial reels.

`--min-shot` is in source seconds (default 1.5 s, which is 6 s on screen at the
4x slowdown). Picks on the review page live in the browser's localStorage until
you press **Export picks.json**, so export before switching machines.

**2. Build and render the reel — `tools/backdrop_resolve.py`** (runs inside
Resolve's scripting MCP on mjolnir). It reads `segments.json` and builds a
timeline at 3840x2160, the size of Apple's own video backdrops (the macOS viewer fills or
letterboxes at display time): crop-to-fill, 4x Speed Warp slow motion, long shots
trimmed to their middle 15 s, short Cross Dissolves, a Dip to Black when the
color jump between shots is large, and fades at both ends so Klonk's loop
restarts through black. Each MCP call must finish within 60 s, so `"action"`
is `"build"`, then `"render"`, then `"status"` polls until the render is done.
Renders land in `<work>/renders/`.

Without the MCP, `tools/backdrop_resolve_run.py` drives the same builder from a
shell on the Resolve machine (Resolve Studio, with **Preferences ▸ System ▸
General ▸ External scripting using: Local**):

```sh
tools/backdrop_resolve_run.py build  --spec <work>/segments.json --timeline full
tools/backdrop_resolve_run.py render --spec <work>/segments.json
tools/backdrop_resolve_run.py wait   --spec <work>/segments.json   # exits 0 when Complete
```

**Requirements and limits today.** The selector uses an NVIDIA GPU (NVDEC/CUDA
for the proxy, `hevc_nvenc` for segments). Speed Warp and external scripting
need **DaVinci Resolve Studio**. The crop targets one aspect (`--aspect`,
default 16:9; `segments` refits crops scored for another aspect). Render time is the bottleneck: Speed Warp at 4x runs at
about 24x real time on an M-series MacBook Air, so a 17-minute reel takes about
6 hours. Play the result from a folder on the internal disk: a clip on an
external volume (even through a symlink) can fail to load in the backdrop view,
and today that failure shows only as black.

Movie-derived output is for personal use and never goes in this repo; the work
directories stay outside it.

---

## Install

klonk requires [Hammerspoon](https://www.hammerspoon.org).

```sh
git clone https://github.com/giantravens/klonk.git
cp -r klonk/Klonk.spoon ~/.hammerspoon/Spoons/
```

Then in `~/.hammerspoon/init.lua`:

```lua
hs.loadSpoon("Klonk")
spoon.Klonk:start()

-- optional hotkeys
spoon.Klonk:bindHotkeys({
  toggle      = {{"cmd", "alt"}, "k"},   -- mute/unmute everything
  toggleMouse = {{"cmd", "alt"}, "m"},   -- mute/unmute mouse clicks + scroll
  togglePresenter = {{"cmd", "alt"}, "p"}, -- show keys and highlight clicks
  settings    = {{"cmd", "alt"}, ","},   -- open Settings
  nextSet     = {{"cmd", "alt"}, "]"},   -- next set
  prevSet     = {{"cmd", "alt"}, "["},   -- previous set
})
```

Reload Hammerspoon. A keyboard icon appears in the menu bar. Choose **Settings…**
for the graphical settings window:

- **Keyboard and mouse sounds:** turn input sounds on, light the **Keys**,
  **Clicks**, and **Scroll** chips you want, choose a set, and adjust volume.
  **Clicks and scroll** can use a different set from the keys (choosing one plays
  a few clicks); performed sets play only from typing, so with one selected,
  clicks borrow your most recent regular set unless you pick one.
  Choosing a set or releasing the volume slider auditions it; **Try sound** plays
  a short typing-and-clicking phrase. **More options** holds category/search
  filters, recent choices, and library actions.
- **Live desktop:** turn animation on, choose a clip from a searchable thumbnail
  gallery, and set its playback speed. **More options** holds rotation, shuffle,
  battery pause, and Apple Aerial sync.
- **Ambient sound:** build a background *mix* — check every soundscape you want
  playing at once (waves and rain together, say), each with its own level. The
  card's switch plays or pauses the whole mix; turning it off never hides the
  checklist, so you can keep adjusting the mix while it is paused. Search and
  filter narrow the list.
- **Presenter mode:** its own card with a main switch; the **Shortcuts and
  special keys only** chip appears when it is on.
- **Tools:** Klonk Studio, Apple Aerial downloads, and your media library folders.

One on/off language runs through the window: a card's switch turns a feature on
or off, and a lit chip is an option that is on. Each tab also carries a small
switch under its title, so you can flip any feature without leaving the tab you
are on, and **All on** / **All off** at the right end of the tab row flip
everything at once (**All on** also unmutes; it never starts Presenter mode,
which stays opt-in because it reveals keystrokes).

Changes apply immediately. Turning a feature off remembers its choice for next
time. **Mute all sounds** stops keyboard, mouse, ambient audio, and previews while
preserving each feature's settings; live desktops continue. When muted, preview
buttons explicitly offer **Unmute and try**, which unmutes all audio and plays
the sample. Only one preview plays at a time; **Stop preview** or closing Settings
ends it. Ambient playback resumes after previewing.

The menu bar keeps direct actions for mute, desktop pause/resume, Presenter mode,
Settings, and Tools. The settings window is bundled with the Spoon and needs no
server. Desktop thumbnails use `ffmpeg` when available (`brew install ffmpeg`);
without it, the labeled desktop picker still works. Thumbnails are static and
loaded on demand. With macOS **Reduce Motion** enabled, desktop animation pauses
on a still frame and automatic rotation pauses too.

macOS will ask to grant Hammerspoon **Accessibility** permission (needed to hear
keystrokes); klonk only *listens* — it never intercepts or alters your typing.

## Presenter mode

Choose **Start Presenter mode** in the Klonk menu, switch it on in **Settings**, or bind
`togglePresenter`, when sharing or recording your desktop. Klonk shows recent
key presses in a centered HUD, preserving the character actually produced
(`a` versus `A`), and flashes a translucent neutral-gray halo around clicks. The overlays
follow the display where you are working and
remain active if Klonk's sounds are muted.
Right-click uses the same halo with a small **R** badge in its upper-right edge;
left-click keeps the ring unmarked.

Special keys held together appear as one evolving chord—`⌘+⌥`,
`⌘+⌥+fn`, or `⌘+c`. Ordinary characters remain separate history elements
even when their physical key-down times overlap during fast typing, so Klonk
never turns normal letter sequences into `a+s`.

On the **Presenter mode** card in Settings, light **Shortcuts and special keys
only**. This keeps navigation, editing keys, function keys, modifiers,
and keyboard shortcuts visible while suppressing ordinary typed characters.
Klonk remembers this filter, but not whether presenter mode itself is running.

Presenter mode is intentionally session-only: it always starts off after a
Hammerspoon reload or restart so keystrokes are never exposed by surprise.
Password fields and other apps using macOS Secure Input may suppress key events;
Klonk warns if Secure Input is already active when presenter mode starts. The
event listener and visual overlays are observe-only and never intercept input.

All personal Klonk media lives together in one visible library:

```text
~/Music/Klonk/
├── ambient/       # long looping soundscapes
├── livedesktop/   # videos and linked Apple Aerials
└── keyboard/      # one folder per keyboard/input-sound set
```

Older `Sounds`, `Ambience`, and `~/.klonk` audio locations remain readable as
migration fallbacks, but every Klonk tool and **Add…** menu now writes to the
unified library. Existing live-desktop files should be moved once from
`~/Movies/Klonk/Wallpapers` to `~/Music/Klonk/livedesktop`.

---

## The built-in sets

The menu taxonomy describes how a set feels and where its sound comes from,
rather than putting every recording into one oversized “samples” bucket:

| Family | Sets | Character |
|---|---|---|
| Recorded keyboards | Cherry MX Black/Blue/Brown/Red, Everglide Crystal Purple/Oreo, Topre Purple Hybrid; typewriters `ibm-selectric-ii` and `olivetti-lettra-22` | real press **and release** recordings, including ABS/PBT variants; the typewriters are real machines, the Lettra with its margin bell, carriage return, and platen ratchet on scroll |
| Interactive moods | performed: `live-chant` `orchestra-build` `film-score` `the-quest` `salon` `khoomei`; scenes: `harpsichord` `hard-drive-music-box` `bagpipe` `jazz-piano` `wurlitzer` `vibraphone` `kalimba` `slap-bass` `schmoove-guitar`; per key: `gregorian` | music that morphs and changes with your keyboard motion; performed sets and scenes follow your phrasing (tempo, held keys, a payoff on period or Return) |
| DJ booth | `techno-build` `classic-house` `block-party` `reggaeton` `dub-techno` `big-beat` `acid-rave` | Tidal-pattern grooveboxes: a sentence is a build, Return is the drop, and every groove (and its tempo range) is yours to edit in Settings |
| Fun sounds | `thock` `telegraph` `ping-pong` `tennis` `cinematic-starship` `tidepool` `forest-floor` `nasa-telemetry` `apollo-control` `atomic-age` `classic-starship` `next-generation` `belt-console` (bundled); `scratchy-quill` `star-voyage` `spark` `splash` (personal library) | themed input-sound worlds: creamy synthesized contact, a recorded telegraph sounder, cleared cinematic, nature, and mission-audio worlds, plus four original synthesized spacecraft consoles from the 1950s to today |

`console` and `crystal` were retired in October 2026; `calligraph` is now
`scratchy-quill`, `jazzy` became `jazz-piano`, and the duplicate personal
`pingpong` folded into `ping-pong`. Saved selections follow the renames.

### Performed sets: `live-chant`, `techno-build`, `classic-house`, `block-party`, `acid-rave`, `orchestra-build`, `film-score`, `the-quest`, `salon`, `khoomei`

Every performer page loads `performer/output.js` first: one shared output stage
(a per-mood loudness trim, a limiter, and a soft clip) between the page's mix and
the speaker, so every mood plays at about the same loudness and none can clip or
overdrive speakers at full volume. `tests/loudness_moods.lua` meters each mood's
real output silently inside Hammerspoon and flags any that peak above -1 dBFS;
the trims in `output.js` are set from its report.

Most sets map one keystroke to one sound. A *performed* set instead treats a
sentence as a musical phrase. `live-chant` sings real Gregorian chant (Dies irae,
Kyrie XI, Veni Creator, Requiem aeternam, Viderunt omnes):

| You | The schola |
|---|---|
| type | sings the next syllable; a neume flows at your tempo |
| type faster or slower | follows your tempo |
| hold keys | sustains the note; letting go releases it into the abbey reverb |
| comma | breathes |
| Backspace | sings the previous syllable again |
| period or Return | sings the phrase's cadence onto the final, an organum fifth beneath |

**The DJ booth.** `techno-build` has six siblings that run on the same live
groovebox, each just a different bundled groove: `classic-house` (four on the
floor at 118-124 BPM, claps on the two and four, an off-beat walking bass),
`block-party` (old-school DJ breaks at 90-104 BPM — boom-bap kick, backbeat
snare, funk bass; Backspace scratches), `reggaeton` (a laid-back dembow riddim
at 88-96 BPM, snares on the 3 and 6 of each half bar), `dub-techno` (techno at
half throttle, 104-114 BPM, four kicks and a lot of space — hold a key to let
the chords bloom), `big-beat` (late-90s breakbeat bangers at 132-140 BPM, the
Prodigy school), and `acid-rave` (132-140 BPM, driving sixteenth hats, and a
squelching sixteenth-note acid line — hold any key to open the filter). A
sentence is a build and Return is the drop in all of them.

**Write your own groove.** With any of these selected, the Keyboard and mouse
tab shows a **Groove pattern** editor: one bar per line in a Tidal-style
mini-notation, each line prefixed with the keystrokes that unlock it. While the
groove plays, a live step grid under the editor lights each line's hits and runs
a playhead across the bar — lines you haven't unlocked yet are dimmed.

```
bpm : 118 128                   # the tempo range your typing speed sweeps
0  : bd*4                       # four on the floor from the first keystroke
4  : [~ oh]*4                   # off-beat open hats at four keystrokes
10 : ~ cp ~ cp                  # claps on two and four
14 : bd(3,8) cb?*8              # a Euclidean kick, sometimes cowbell
18 : [~ a1 a1 a1] [~ a1 <a1 c2> a1] [~ a1 a1 a1] [~ a1 a2 a1]
```

Supported: sequences, `~` rests, `[groups]`, `x*n`, `x!n`, `<alternation>` per
bar, `x?` sometimes, Euclidean `x(k,n,rotation)`, `x^` accents and `x_` ghosts
(they stack), sounds `bd sd cp hh oh rim cb sh`, bass notes (`a1`, `cs2`,
`bb1`), and six optional directives: `bpm : low high` (the tempo range),
`swing : 56` (every other sixteenth lands at 56% of its pair),
`kit : tr-808` (sampled drums — `tr-808`, `electronic`, or `power`, rendered
from GeneralUser GS by `tools/build_drums.py`; without a kit the drums are
synthesized, which is `techno-build`'s protected original sound),
`bass : fingered` (the bass voice — `fingered` or `synbass` sampled, `stab` a
synthesized dub chord stab with root and fifth; without it
the synthesized squelch bass plays, which the acid and dub sets keep because
holding a key opens its filter),
`lead : piano` (a melody instrument — `piano`, `epiano`, `organ`, `saw`, or
`pluck`; with one chosen, notes from `c3` up play on it instead of the bass), and
`feel : classic` (no humanized timing or velocity, no stereo pan, no room —
the tight machine mix `techno-build` ships with; everything else defaults to
the modern feel). While the groove plays, the editor lights up live-coding
style: each sound token flashes in the source as it fires. To audition every
GeneralUser GS kit against the real grooves (including kits Klonk doesn't
ship), run `python3 tools/drum_bench.py`.
Errors show as you type; **Apply** takes over at the next bar. Your pattern is
saved per set to `~/Music/Klonk/patterns/<set>.txt`; **Reset** returns to the
set's bundled `pattern.txt`.
The parser (`performer/mini.js`) is Klonk's own clean-room subset;
Strudel, the JavaScript port of TidalCycles, is AGPL and is not included.

`orchestra-build` builds a phrase the same way with a sampled orchestra: each
keystroke plucks a pizzicato note of the current chord over a string pad, the
harmony walks D minor to the dominant (A), cellos, horns, and brass join as the
sentence grows, and at full strength keystrokes roll the timpani. Holding keys
swells it, a comma breathes, Backspace steps back a chord, and period or Return
lands the cadence with timpani, bass drum, and crash, in D major if you built to
the dominant. Notes are FluidSynth renders of GeneralUser GS
(`python3 tools/build_orchestra.py`), repitched from a three-semitone grid.

`film-score` builds an action-film cue around one theme, original to Klonk: a horn
call that climbs D-A-D, sighs down over B-flat, and answers itself a step higher.
The first keystroke starts the pulse (low strings in sixteenths with 3-3-2 accents
over a D minor pedal). Sections then join on half-phrases, one at a time: the horns
state the theme; the strings answer it an octave up, marked by one braam; the tutti
adds choir, low brass, snare and tom fills; and a long sentence earns the lift, a snare
roll and riser into the whole score a whole step higher, with the second braam.
Typing speed sets the tempo (112-132 BPM), held keys crescendo, a comma is the
trailer gap (a silent bar), and Backspace is a reverse-cymbal whoosh. Return stops
everything dead and, a beat later, lands the trailer cadence: B-flat, C, D major,
short-short-long, with the whole orchestra, a sub boom and a growl. A period is one
D minor hit, the end of a line rather than the film. Every note starts a few
milliseconds late and a little uneven, as players do. Its sequencer and sampler run
in an AudioWorklet; the notes are GeneralUser GS renders
(`python3 tools/build_orchestra.py cinematic`).

`the-quest` (formerly war-chant) is a video-game quest theme: a synthesized growling choir in the kargyraa style: each
keystroke chants a syllable (HA, O, HA, OM) snapped to the ritual's sixteenth-note
grid, over a growled drone an octave below the voices; war drums, an answering
higher choir, metal hits and a frenzy join as the sentence grows, a comma
breathes, Backspace swells the growl, and period or Return is the SHOUT. The
growl is period doubling: every other glottal pulse is weaker, which puts a
subharmonic an octave down. No samples.

`salon` is chamber music in a small, warm room, Versailles or Vienna: each
keystroke plays the next note of a real theme, alternating the Minuet in G
(BWV Anh. 114) and the opening of Mozart's *Eine kleine Nachtmusik*. The cello
takes the bass at each bar; the viola, a second violin a third below, and the
harpsichord continuo join as the sentence grows. Typing speed shapes the
phrasing, a held key trills, a comma lifts the bow, Backspace replays a note, and
period or Return plays a galant cadence: a trill over the dominant seventh
resolving home. The harpsichord is Klonk's physical model tuned to A440
(`python3 tools/build_orchestra.py chamber`).

`khoomei` is Mongolian and Tuvan throat singing on the open steppe, from real
recordings: each keystroke plays the next note of sygyt (the whistled overtone
melody above a drone) in the order the singer sang it, over a soft drone tuned to
his own fundamental. A galloping hoof rhythm, a morin khuur bowing a fifth drone,
and deep kargyraa recordings join as the sentence grows; period or Return plays
the singer's own ending. Recordings: Alfonso Perez, recorded at MTG (Universitat
Pompeu Fabra), uploaded to Freesound by Bram, packs
[Alfonso - Sygyt](https://freesound.org/people/Bram/packs/1190/) and
[Alfonso - Kargyraa](https://freesound.org/people/Bram/packs/1189/), CC BY 4.0;
sliced into 375 notes by `python3 tools/build_khoomei.py`. Without the recordings
the performer synthesizes the sygyt whistle: one bright glottal source through a
vowel body plus a very narrow resonance parked on a single harmonic of the drone.

### Instrument scenes

The instrument sets are performed too: each is a scene with a style, played one
phrase at a time by `performer/scene.js` from data in `performer/scenes.js`. Keys
perform the scene; mouse clicks still use the set's own sounds.

| Set | Scene | What your typing plays |
|---|---|---|
| `harpsichord` | Prelude | J. S. Bach, Prelude in C (BWV 846), arpeggio by arpeggio, on Klonk's harpsichord model |
| `hard-drive-music-box` | Lullaby | Brahms' Wiegenlied in A-flat on the box's own recorded comb; Return winds it down |
| `bagpipe` | Highland | Scotland the Brave (traditional; The Session setting 31611, in G) over the drones, pipe-band drums joining |
| `jazz-piano` | After Hours | generated bebop lines over ii-V-I, walking upright bass, comping, ride |
| `wurlitzer` | Soul Kitchen | generated gospel-soul lines over a minor vamp, an amen cadence |
| `vibraphone` | Late Lounge | generated vibes lines, upright bass, soft rolled chords |
| `kalimba` | Mbira Circle | interlocking cyclic figures, hosho shaker, an echoing second part |
| `slap-bass` | Funk Groove | a written slap riff (pops and ghost notes), hats, backbeat, kick |
| `schmoove-guitar` | Rio | bossa-nova comping: thumb on root and fifth, syncopated chords |

Generated lines are seeded per scene and bar, so they are varied but reproducible.
`python3 tools/build_scenes.py` renders each scene's note bank. To check that every
mood actually sounds, run `tests/live_moods.lua` inside Hammerspoon (see its header).

They live with the instrument sets under **Interactive moods**: music that morphs
and changes with your keyboard motion. (Older `musical` and `performed` category
tags read as Interactive moods.) The grooveboxes get their own **DJ booth**
family, since their grooves are editable patterns rather than fixed arrangements.
`techno-build` treats a sentence as a build and Return as the
drop: the first keystroke starts the kick, more keystrokes add off-beat hats,
claps and sixteenths, a rolling bass, then a snare roll and riser; typing speed
sets the tempo inside the groove's `bpm` range; held keys open the bass filter;
a comma drops the kick for a bar; Backspace scratches; period or Return lands
POW on a fresh downbeat and two bars of the full groove. `classic-house`,
`block-party`, and `acid-rave` are the same engine with different bundled
grooves and tempo ranges. Everything is synthesized inside an
AudioWorklet that counts samples, because hidden web pages throttle timers to
about one tick per second.

A set folder with a one-word `performer` file (`gregorian`, `techno`) is played by
a hidden Web Audio page (`Klonk.spoon/performer/<kind>.html`) instead of WAV pools. Its voices are VocalSet
recordings and its chant encodings come from
[Synth_Gregorian](https://github.com/BrendanJamesLynskey/Synth_Gregorian) (MIT);
`python3 tools/build_performer.py` rebuilds the assets from a pinned commit. See
`Klonk.spoon/performer/CREDITS.md`. Measured latency: about 4 ms to reach the page
plus 28 ms of audio output.

### Musical sets — where each sound comes from

Every musical set says in its `SOURCE.txt` whether it is synthesized or sampled,
and credits any recording it uses.

| Set | Source | Notes |
|---|---|---|
| `vibraphone` | synthesized (sine partials, tremolo) | minor pentatonic |
| `kalimba` | synthesized (inharmonic tine partials) | minor pentatonic |
| `harpsichord` | synthesized physical model after Välimäki, Penttinen, Laurson, Erkut, and Knif, [“Model-based sound synthesis of the harpsichord”](https://www.akustinenseura.fi/wp-content/uploads/2013/08/o02.pdf) (BNAM 2004) | per-key loop gain and loss filter, 12–50% plucking point, two 8′ choirs and a 4′, an 8-branch soundboard network, a damper sound on key-up, rolled chord on Return; tuned to A4 = 415 Hz |
| `jazz-piano` | **sampled**: [Open Samples](https://github.com/pumodi/open-samples) “Dusty Upright Piano” and “Bohemian Upright Bass” | D dorian notes, sixths, a crushed blue note, a rootless Dm9 on Space, G13→Cmaj9 on Return; mouse clicks walk the upright bass |
| `wurlitzer` | **sampled**: Open Samples “Wurlitzer 200A Electric Piano” raw reeds at four dynamics | mellow mp takes for keys in C minor pentatonic, a rootless Cm9 on Space, a hard-hit Bb13 bark into Cm9 on Return, low reeds on click |
| `hard-drive-music-box` | **sampled**: Open Samples “Hard Drive Music Box”, a paper-tape music box gaffer-taped to an empty hard drive case | Ab major, both recorded takes of every note alternate, played as recorded (its comb runs 15–45 cents sharp); silent on release |
| `bagpipe` | **sampled**: [FreePats “Bagpipe in G”](https://github.com/freepats/bagpipe), recorded by Gilles Sadowski, CC0 | chanter notes on both drones with a high-G gracenote, a birl on Backspace, a run to a held high G on Return |
| `gregorian` | rendered with FluidSynth from [GeneralUser GS](https://github.com/mrbumpy409/GeneralUser-GS) choir voices, in a cathedral reverb | D dorian chant; a held organum drone (D and A in fifths) from the first key until Return, which sings a melisma to an Amen |
| `slap-bass` | rendered with FluidSynth from GeneralUser GS slap basses | thumb slaps in E minor pentatonic, popped octaves, ghost notes on key release, a lick ending in a big octave on Return |
| `schmoove-guitar` | rendered with FluidSynth from GeneralUser GS (nylon-string guitar) | fingered m9/13/maj9/7♭13 comping stabs, dead-string chucks, a slow Cmaj9 on Return; the scene comps bossa nova on the same guitar |

Regenerate one set without touching the others:
`python3 tools/generate.py Klonk.spoon/sounds --only=harpsichord`. The sampled
set downloads its recordings once, pinned to an Open Samples commit, into
`~/.cache/klonk/open-samples`.

Saved Studio remixes appear first under **Environments**. Older personal sets
tagged `samples` are read as **Recorded keyboards** automatically.

## Add your own sets

Drop a folder of WAVs into `~/Music/Klonk/keyboard/<name>/` (the menu's **Add sound
sets…** opens it). The naming convention:

```
down1.wav … downN.wav    generic key-down (a random one plays per key)
up1.wav   … upN.wav       key-up / release
space.wav  enter.wav  backspace.wav    dedicated keys
click1.wav … clickN.wav  mouse-down    (optional; falls back to down)
clickup.wav rightclick.wav             (optional; fall back to up / click)
scroll1.wav … scrollN.wav mouse wheel / trackpad scroll tick (optional → up)
```

Any subset works — klonk plays whatever's present. `enter.wav` is your Return
ding, so give it some ring. Omit the mouse files and a click simply reuses your
`down`/`up` sounds.

## Build a set from any samples

Got a folder of one-shot recordings — paper crinkles, ping-pong bounces, sparks,
console blips? `tools/make_set.py` slices, trims, normalizes, and maps them onto
the whole convention (keys **and** mouse voices) in one shot:

```sh
python3 tools/make_set.py ~/sounds/paper scratchy-quill    # -> ~/Music/Klonk/keyboard/scratchy-quill
python3 tools/make_set.py ~/sounds/console console-ui --enter "Working.m4a" --space "Door Chime.aif"
```

It **prints a manifest first** — every input's duration and attack, then which
source landed on which role — so you see its decisions before trusting the audio.
`--enter FILE` / `--space FILE` pin a semantic sound to a key (and keep it out of
the random keystroke pool, so a door chime doesn't fire on every letter). Short
samples become keys and clicks; the fullest becomes space/enter. Needs `ffmpeg`.
Output lands in your personal dir, never the repo.

## Build a set from ONE recording

Don't have pre-cut samples? Capture one continuous recording and let
`tools/slice_recording.py` find the hits: it runs transient detection over the
whole file, prints a manifest of every detected hit (time, duration, peak,
attack), slices them into one-shots, and hands them to `make_set.py`:

```sh
python3 tools/slice_recording.py recording.m4a myset --dry-run   # look first
python3 tools/slice_recording.py recording.m4a myset --bell      # then build
```

The natural capture tool on macOS is [Piezo](https://rogueamoeba.com/piezo/)
(or any app-audio recorder): set its **source to the app making the sound** —
QuickTime's audio recording only captures microphones, i.e. your speakers
re-recorded through the room. Tap objects near a real mic, or play a video, a
game, a synth page in the browser; ~10–30 distinct hits with a beat of quiet
between them make the best material. Tune `--thresh` (onset sensitivity) and
`--gap-ms` (quiet time separating two hits) against the `--dry-run` manifest
until the hit count matches what you heard; `--keep-slices DIR` saves the raw
one-shots for hand-curation. Needs `ffmpeg`.

## The studio — see and organize your sound world

Choose **Open Klonk Studio…** in the menubar to start its localhost server on
demand and open it in your browser. The Studio makes the whole setup visible: a
keyboard where every key shows which sound it plays, a mouse cluster, and a
library of all your sets and ambient sounds. It can also be started manually:

```sh
python3 tools/studio.py          # then open http://127.0.0.1:8801 (Studio itself lives in Klonk.spoon/studio/)
```

- **Click any key** (or just type in the test bar) to audition it; the detail
  panel shows the exact files behind that role — length, attack, ring time,
  and how many voices the engine will bank for it.
- **Dashed keys are fallbacks**: a set with no `click1.wav` shows the mouse
  borrowing the `down` pool, so the engine's fallback chains are visible
  instead of implicit.
- **Every set gets a chunky ↔ flowy meter**, measured from the audio itself:
  ring time (how long the tail stays audible) plus attack sharpness. Real
  recorded keyboards read chunky; the pentatonic musical sets read flowy.
- **Live apply**: with the Hammerspoon CLI installed (`hs.ipc.cliInstall()`
  once in the HS console), "apply to Mac" switches the running engine to the
  set or ambient sound you're previewing — the studio header shows what's live.

The studio is a *view* over the same folders the Spoon plays — it keeps no
state of its own, needs no dependencies (Python stdlib only), and binds to
localhost.

### Environments — remix sounds across sets

The studio can also **edit**: click any key, drag its volume, or hit
"swap sound…" to assign that role a sound from *any* set in your inventory —
the harpsichord's rolled Return on a browns keyboard, LCARS scroll glides, the
telegraph clack for right-click. Everything previews live in the page (nothing
is written while you experiment), and saving compiles the remix into a plain
set folder in `~/Music/Klonk/keyboard/<name>/`:

- **Per-sound volume is baked, not configured** — a gain of 60% rewrites the
  WAV's samples at compile time, so the engine plays a quieter file with zero
  new code paths.
- The recipe is saved alongside as `environment.json`, so an environment stays
  editable (reopen it in the studio, tweak, re-save) and self-describing.
- An environment can carry its **ambient sound** and a pinned `voices` count;
  "save + apply" switches the whole mood — keys and ambient sound together.
- To the engine an environment is just another set (it appears in the menu
  under **Environments**); deleting one from the studio never touches the
  source sets it borrowed from.

## Ambient sounds

klonk can also play **looping background soundscapes** under your typing — check
as many as you like on the **Ambient sound** settings card and they layer
together, each at its own level (waves plus rain plus a fire, if that's your
mood). The card's switch plays or pauses the whole mix without forgetting it. It
now ships all ten ambience tracks from
[Mechvibes DX](https://github.com/hainguyents13/mechvibes-dx/tree/main/assets/sounds):
`chatter`, `cricket`, `fire`, `forest`, `ocean`, `rain`, `river`, `stream`,
`thunderstorm`, and `wind`. The original CC0 ambient sounds remain available as
`synth-rain`, `surf`, and `synth-wind`.

Drop your own long, loopable audio into `~/Music/Klonk/ambient/<name>.m4a`
(waves, a thunderstorm, a starship bridge hum) and it joins the list. Ambient sounds are
independent of the keystroke switch and resume across restarts. You can audition
all bundled ambient sounds alongside the keyboard player on the
[browser preview](https://giantravens.github.io/klonk/previews/gallery.html).

**Scenes that never repeat.** The checklist layers whole sounds live; a *scene*
is a pre-authored layering that also adds randomly-timed one-shot events, and it
appears in the checklist as one entry you can tick alongside any other sound. A
single short file loops audibly, so Klonk also plays *scenes*: `rainy-woods`,
`campfire-night`, and `stormy-coast` layer three ambient sounds of different
lengths, each looping on its own from a random point.
They drift against each other, so the mix never lines up the same way twice. A
scene is a small text file (`ambience.lua` documents the format), so write your
own as `~/Music/Klonk/ambient/<name>.scene`:

```text
bed   rain        0.8      # an ambient sound by name, looping, at this gain
bed   forest      0.5
event owl.wav     0.7      # optional one-shots: a file beside the scene, or a name
every 20 60                # seconds between one-shots, chosen at random
```

Scenes play in Klonk itself; the browser preview and Studio list single files only.

### Ambient beds from a film's score — `tools/ambient_generator.py`

The audio companion to [backdrop reels](#backdrop-reels-from-films). A reel slows a
film's best shots 8x into a moving desktop; this finds the film's best music and
stretches it 8x into a long, held-note ambient loop: same pitch, no rhythm, chords
that hang. Strings and choir come out sounding like slow synth pads. The loop goes in
`~/Music/Klonk/ambient/` and plays from the **Ambient sound** card like any other.

```sh
# WORK is a backdrop_reel.py work folder: its proxy and speech stages must have run
uv run --script tools/ambient_generator.py make WORK --name dune-score
cp WORK/music/dune-score.m4a ~/Music/Klonk/ambient/
```

`make` is `select` then `stretch`. Run them on their own to tune: `select` again with
another `--budget` or `--max-per-run` takes seconds, and `stretch SOURCE OUT --start S
--dur D` stretches any audio or video file by hand, film or not.

**1. Select: find the music worth stretching.** The stretch keeps a sound's pitches
and throws away its timing. Tonal music becomes held chords. Anything noisy
(explosions, cannon, engines, surf, screaming) becomes a louder smear of noise, and
silence stays silent. So the tool cuts the film's audio into 5-second cells and
rejects, in order, any cell that:

| Verdict | Test |
|---|---|
| before film | starts before `film_start` in `meta.json` (default 90 s): studio logos carry their own fanfares |
| speech | overlaps dialogue found by `backdrop_reel.py speech` (0.5 s margin) |
| quiet | is below −50 dBFS |
| noisy | has spectral flatness ≥ 0.03, the measure of noise versus tone |
| sfx | scores ≥ 0.15 on an effects label (explosion, gunfire, screaming, engine…) |
| not music | scores below 0.35 on every music label |

The last two use [AST](https://huggingface.co/MIT/ast-finetuned-audioset-10-10-0.4593),
an audio classifier trained on AudioSet's 527 sound labels. The noise test is what makes
it work: the classifier called the *Master and Commander* battle "Music" (correctly:
there is score under the cannon), but its flatness of 0.053 marks it as mud. Tuned on
passages judged by ear, scores sit around 0.002–0.007 and battles at 0.05.

Kept cells join into runs. A single rejected cell inside a run is bridged, and runs
shorter than 20 s are dropped. Runs rank by length × how much more musical than
effects-like they are. The best are taken until 270 s of source (36 minutes once
stretched), at most 90 s from any one run so the loop draws on several scenes, then
put back in film order. `WORK/music/candidates.json` lists every cell's verdict and
scores, so you can see why any moment was or wasn't used.

**2. Stretch: [Paulstretch](https://hypermammut.sourceforge.net/paulstretch/)** (Paul
Nasca's extreme time-stretch). Each overlapping slice of audio keeps its spectrum
and gets random phases, so pitch stays put while time expands.

- **Centre channel dropped.** A 7.1 or 5.1 track is downmixed without the centre
  channel, where films carry dialogue.
- **0.5 s slices** (`--window`). Each harmony stays clean and the melody keeps its
  shape. Two-second slices smear successive chords into each other, which sounds
  dissonant.
- **8x** (`--stretch`), to match the reels. Effects-heavy audio doesn't improve at 2x
  or 4x: it is a selection problem, not a stretch setting.
- **Each scene stretched on its own,** then matched in loudness, so a quiet scene
  doesn't arrive 20 dB under a loud one.
- **Joined with a dip.** An 8 s fade out, 1 s of silence, an 8 s fade in, so two
  scenes in different keys never sound together. It's the audio twin of the reel's
  dip to black, and the loop wraps the same way. A single span instead loops
  seamlessly with a crossfade.
- Peak set to −1 dBFS; written as 24-bit FLAC plus a 256 kbps AAC `.m4a` for Klonk.

*Dune* (2021) is a good example. From 1,865 cells it kept 522 and chose three scenes:
the stillsuit tent at night, Paul's vision of Chani on the dune, and the end credits.
The result is 35 minutes of Zimmer's voices and drones, slowed to near-stillness.

The first run on a film decodes its soundtrack (15–70 minutes for a 7.1 TrueHD track)
and classifies it (about 30 minutes on CPU). Both are cached in `WORK/music/`.
Like the reels, the loops are derived from the film: make them from media you own,
for your own use.

## Real recorded keyboards

Ten real mechanism/material combinations now ship with Klonk, converted from the
[Mechvibes DX keyboard collection](https://github.com/hainguyents13/mechvibes-dx/tree/main/soundpacks/keyboard):

- Cherry MX Black, Blue, and Brown with both ABS and PBT keycaps
- Cherry MX Red with ABS keycaps
- Everglide Crystal Purple and Everglide Oreo
- Topre Purple Hybrid with PBT keycaps

Each set preserves eight distinct presses, four authentic releases, and dedicated
Space, Return, and Backspace recordings. The conversion tool observes every v2
pack before running, predicts its output, then reports actual counts and failure
classes:

```sh
git clone https://github.com/hainguyents13/mechvibes-dx.git /tmp/mechvibes-dx
python3 tools/import_dx_keyboards.py --source /tmp/mechvibes-dx
python3 tools/build_gallery.py
```

Every generated folder contains a `SOURCE.txt` with the upstream pack link,
pinned commit, license, source-audio hash, and source-config hash. Recordings and
pack configs are credited to [Hải Nguyễn](https://github.com/hainguyents13) and
Mechvibes DX under its [MIT license](https://github.com/hainguyents13/mechvibes-dx/blob/main/LICENSE).

For additional older community packs, the easiest source is the open-source
[Mechvibes sound-pack library on GitHub](https://github.com/hainguyents13/mechvibes).
Its packs contain recordings of real switches such as Cherry MX Blue, Cherry MX
Brown, and Holy Panda. **Recording credits:** the Cherry MX Blue and Cherry MX
Brown packs are by [Hải Nguyễn](https://github.com/hainguyents13), creator of
Mechvibes. The Holy Panda recordings are by
[Thomas Lai](https://github.com/tplai/kbsim); [Rob Landers](https://github.com/withinboredom)
adapted that pack for Mechvibes. The Cherry MX, Everglide, and Topre packs from that library already ship with
Klonk. To convert another pack, clone the library and run the converter; upstream
now keeps its packs under `soundpacks/keyboard/`, the layout the converter reads:

```sh
git clone https://github.com/hainguyents13/mechvibes.git ~/src/mechvibes
python3 tools/import_dx_keyboards.py --source ~/src/mechvibes cherrymx-red-abs
```

It prints a manifest before converting, needs `ffmpeg` (`brew install ffmpeg`),
and records the source commit and input hashes in the set's `SOURCE.txt`. The
older single-sprite importer (`import_pack.py`) was retired in November 2026,
when upstream rewrote its history and the `src/audio/` packs it fetched stopped
existing; the Holy Panda pack went with them. For any other pile of recordings,
use `tools/make_set.py` or `tools/slice_recording.py`.

## Tune the synthesized sets

Every timbre is a few numbers in `tools/generate.py` — partials, decay, the
pentatonic scale, the mechanical impact model. Edit and regenerate:

```sh
python3 tools/generate.py Klonk.spoon/sounds   # rewrite the bundled sets
python3 tools/build_gallery.py                 # rebuild the browser demo
```

---

## How it works

- **A set is a folder of WAVs.** The engine never learns what "Cherry MX Blue"
  or "vibraphone" *is* — synthesis and real recordings land in the same
  `down1.wav` / `space.wav` convention and play identically. The contract is the
  filesystem, not the code, which is why adding real samples took zero engine
  changes.
- **Held sounds.** A set may add `sustain.wav`, a seamless loop the engine holds
  under the playing: the first key or click starts it, more input keeps it
  going, Return ends it (the set's `enter.wav` carries the closing flourish),
  and six seconds of quiet fade it out. The bagpipe uses it for its drones.
- **Zero idle cost.** A set is preloaded into `hs.sound` objects when selected,
  so a keystroke is a table lookup + play with no disk I/O. The `eventtap` is
  observe-only (`return false`) — it hears keys, never swallows them.
- **One listener, two outputs.** Presenter mode and input sounds share that
  event tap. Muting sounds disables audio work without blinding presenter mode;
  turning presenter mode off removes its HUD and any in-flight click rings.
- **Return is per-set.** Each set's Return sound lives in its own `enter.wav`:
  Telegraph uses a recorded physical action, the harpsichord rolls a chord, and
  LCARS plays its recorded "Working" sound — no universal overlay.
- **Voices layer, adaptively.** A single `hs.sound` is monophonic — retriggering
  it cuts its own tail — so each sound is loaded as a *bank* of copies the engine
  round-robins through, letting fast keystrokes ring out and overlap into a wash.
  The bank size is sized to each sound's own length (≈one voice per 0.1s, capped
  at `Klonk.voices`, default 6): a short recorded-keyboard clack resolves to a
  single crisp voice, while a long sample (kalimba, ping-pong, tennis) fans out
  and layers. Drop a `voices` file (one integer) in a set folder
  to pin it at that many voices.
- **Mouse for free.** The same `eventtap` also taps left/right mouse and scroll.
  A click plays through a `click`→`down` fallback chain and a scroll through
  `scroll`→`up`, so every existing set voices the mouse with no new files. Scroll
  is throttled and ignores the inertial *momentum* phase, so a flung trackpad
  swipe ticks gently instead of roaring.
- **The video desktop is a browser, not a player.** The wallpaper is a muted,
  looping `<video>` inside an `hs.webview` pinned below the desktop-icon layer — so
  slow motion is one HTML property (`playbackRate`) with no re-encoding, and a
  local clip plays by *relative* name from a wrapper page written into the same
  folder. That relative-name trick is also why a symlink to a root-owned Apple
  Aerial under `/Library` plays: WebKit resolves it within the folder it was
  granted. Aerials are linked, never copied, and the sync reads Apple's own JSON
  catalogs (both stores') for their names.

## License & credits

- **Code** (`Klonk.spoon/init.lua`, `tools/`): MIT — see [LICENSE](LICENSE).
- **Synthesized bundled sounds** (`Klonk.spoon/sounds/`): originals released
  **CC0** (public domain) — use them anywhere. Recorded and sampled sets carry a
  `SOURCE.txt` beside their audio.
- **Sampled musical sets** (`Klonk.spoon/sounds/jazz-piano/`, `wurlitzer/`,
  `hard-drive-music-box/`): derived from
  [Open Samples](https://github.com/pumodi/open-samples) recordings (“Dusty
  Upright Piano”, “Bohemian Upright Bass”, “Wurlitzer 200A Electric Piano”,
  “Hard Drive Music Box”) by Jeffrey Brice and contributors,
  under the Open Samples Permissive Use Public License v2: royalty free for sound
  playback, redistributable non-commercially, and not to be resold or repackaged
  for sale. These sounds are not CC0.
- **Bagpipe** (`Klonk.spoon/sounds/bagpipe/`): derived from
  [FreePats “Bagpipe in G”](https://github.com/freepats/bagpipe), recorded in 2020
  by Gilles Sadowski on a bagpipe designed by Rémy Dubois and built by Olle Geris,
  CC0 public domain.
- **General MIDI sets** (`gregorian/`, `slap-bass/`): rendered offline with
  [FluidSynth](https://www.fluidsynth.org) from
  [GeneralUser GS](https://github.com/mrbumpy409/GeneralUser-GS) v2.0.3 by
  S. Christian Collins, whose license permits use in software projects. The
  generator fetches the bank once (pinned commit, SHA-256 checked) into
  `~/.cache/klonk/soundfonts/`; rendering needs `brew install fluid-synth`.
- **Khoomei recordings** (`Klonk.spoon/performer/khoomei-samples.js`): throat
  singing by Alfonso Perez, recorded at MTG (Universitat Pompeu Fabra), uploaded to
  Freesound by Bram (packs 1189 and 1190), licensed
  [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/). Sliced and re-encoded.
- **Harpsichord model**: parameters from Välimäki et al., “Model-based sound
  synthesis of the harpsichord,” Joint Baltic-Nordic Acoustics Meeting 2004.
- **Ambient collection** (`Klonk.spoon/ambient/`): the `synth-*` WAVs are Klonk
  originals released as **CC0**. The other ten tracks come unchanged from
  [Mechvibes DX](https://github.com/hainguyents13/mechvibes-dx/tree/main/assets/sounds),
  copyright © 2026 [Hải Nguyễn](https://github.com/hainguyents13), under its
  [MIT license](https://github.com/hainguyents13/mechvibes-dx/blob/main/LICENSE).
  See [`Klonk.spoon/ambient/SOURCE.md`](Klonk.spoon/ambient/SOURCE.md) for the
  pinned source commit, hashes, and credits found in the files' metadata.
- **Recorded-keyboard previews** (`previews/recorded-keyboards/`): Cherry MX Blue
  and Brown recordings by [Hải Nguyễn](https://github.com/hainguyents13); Holy
  Panda recordings by [Thomas Lai](https://github.com/tplai/kbsim), adapted for
  Mechvibes by [Rob Landers](https://github.com/withinboredom). The MIT-licensed
  packs are converted and embedded in the browser test, not installed with the Spoon.
- **Typewriters** (`Klonk.spoon/sounds/ibm-selectric-ii/`, `olivetti-lettra-22/`):
  sliced by `tools/build_typewriters.py` from two CC0 Freesound recordings,
  [IBM Selectric II](https://freesound.org/people/secretmojo/sounds/224012/) by
  secretmojo and [Olivetti Lettra 22](https://freesound.org/people/keithpeter/sounds/123344/)
  by keithpeter. The Selectric take has no carriage return (its bell is broken, the
  recordist notes), so its Return is the fullest strike. Each set's `SOURCE.txt`
  lists the preview hash and the second of the recording every sound came from.
- **Bundled mechanism recordings** (`Klonk.spoon/sounds/cherrymx-*`,
  `Klonk.spoon/sounds/eg-*`, and `Klonk.spoon/sounds/topre-*`): converted from
  [Mechvibes DX's keyboard packs](https://github.com/hainguyents13/mechvibes-dx/tree/main/soundpacks/keyboard),
  copyright © 2026 [Hải Nguyễn](https://github.com/hainguyents13), MIT. Each
  set's `SOURCE.txt` records the exact upstream pack, commit, and input hashes.

Built with [Hammerspoon](https://www.hammerspoon.org).

## Settings verification

Run `lua tests/settings_test.lua`, `lua tests/presenter_test.lua`, and
`lua tests/aerials_test.lua` (Aerial catalog, plan, sync, and download), and
`lua tests/ambience_test.lua` (layered ambient scenes) for the
state-contract and Presenter regressions. `tests/settings_live.js` exercises the
actual WKWebView controls, including silent previews, and restores the starting
preferences in a `finally` block. Run it with the settings window open:

```lua
local f = assert(io.open("/path/to/klonk/tests/settings_live.js"))
local script = f:read("*a"); f:close()
spoon.Klonk._settingsView:evaluateJavaScript(script)
-- After completion, inspect window.klonkTestResult via evaluateJavaScript.
```

The live check needs populated sound and desktop libraries. It temporarily changes
settings; run it when nobody is interacting with the window. Settings operations
emit start/finish events with elapsed time and success/failure classification to
the Hammerspoon Console. No typed content is recorded.
