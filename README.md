# zrb-avatar

A companion for [zrb](https://github.com/state-alchemists/zrb): a 3D character in a small,
see-through window that stays on top of everything else.

She idles on her own — breathing, shifting her weight, glancing around, stretching — shows what
zrb is doing and how it feels, moves her mouth with zrb's voice, dances while you play music,
plays animations of your own, and can start a conversation herself.

## Contents

1. [Quick start](#quick-start)
2. [Her states](#her-states)
3. [Her tools](#her-tools)
4. [Her own choices](#her-own-choices)
5. [Music, talking first, nudging](#music-talking-first-nudging)
6. [Who moves her](#who-moves-her)
7. [Animations](#animations)
8. [Changing the model](#changing-the-model)
9. [The window](#the-window)
10. [The desktop app](#the-desktop-app)
11. [Configuration](#configuration)
12. [How it fits together](#how-it-fits-together)
13. [Test](#test)
14. [Releasing](#releasing)
15. [Credits](#credits)

## Quick start

```sh
# into the environment zrb itself runs from: the module zrb imports, and the `zrb-avatar`
# command on your PATH. `pipx inject` without `--include-apps` links no command.
pipx inject --include-apps zrb zrb-avatar   # if zrb came from pipx
# pip install zrb-avatar                     # if zrb came from pip, in that same venv
# from a checkout: pip install -e .

# once, e.g. in ~/.zshrc: load the zrb side into every zrb chat
export ZRB_INIT_MODULES="${ZRB_INIT_MODULES:+$ZRB_INIT_MODULES,}zrb_avatar.zrb_init"

mkdir -p ~/.zrb/avatar/models && cp my.vrm ~/.zrb/avatar/models/   # a model: see Changing the model
zrb-avatar my                    # (re)start the server, open a window with my.vrm
zrb chat
```

zrb imports `zrb_avatar.zrb_init`, so the package has to be importable by the zrb process.
`pipx inject --include-apps zrb zrb-avatar` puts it there and links the `zrb-avatar` command
beside `zrb`; without `--include-apps` the package arrives but the command does not, and
`zrb-avatar my` is not found. One copy then serves both the window and the module zrb loads.
A machine that never runs zrb can `pipx install zrb-avatar` on its own and stop there. The
zrb side needs zrb 4.21.0 or newer, the first release with `zrb.plugin`; the `zrb` extra
declares that floor (`pip install -e ".[zrb]"` in a checkout). A
white-labeled zrb reads `<its prefix>_INIT_MODULES` — `_ZRB_ENV_PREFIX` names that prefix — so
replace `ZRB` in the export above with it. If a profile line still exports
`ZRB_INIT_SCRIPTS=...zrb_avatar/zrb_init.py`, remove it first: with both, the module loads twice
and every hook and tool registers twice.

The window is a small desktop app: download it from the
[releases](https://github.com/state-alchemists/zrb-avatar/releases), or build it (see
[The desktop app](#the-desktop-app)). Without it, `zrb-avatar` opens the page in your browser.

**What `zrb-avatar` does.** It opens the Windows build from WSL, the installed app on macOS, or
Electron from `app/` in a source checkout (`ZRB_AVATAR_APP` overrides the program), and restarts the
server each time — so the server always runs the current code with your current settings, and open
windows reload by themselves.

- The server keeps running across chats; its output goes to `zrb-avatar.log` in the temp folder.
- `pkill -f "[z]rb_avatar serve"` stops it (or Ctrl-C if you started `zrb-avatar serve` in a
  terminal).
- The order does not matter: the window waits for the server, reloads when the server restarts, and
  zrb skips sending while either is missing.
- If a model cannot be loaded, the window says so in red, naming the file and the step that failed,
  and tries again every few seconds. While a model is still arriving the line counts its megabytes,
  so a phone on a slow link shows how far it has got rather than a black page. If the count stops
  moving for fifteen seconds, the line says the download stalled — a fetch that hangs never errors
  by itself, and waiting for ever is the one failure a reader cannot tell from a slow link.

## Her states

The glow says what zrb is doing, and the state decides which animations loop.

| Glow | State | Sent by |
| --- | --- | --- |
| cyan | idle | `Stop`, `StopFailure`, `SessionStart` |
| violet (head tilts) | thinking | `UserPromptSubmit`, `PostToolUse`, `PostToolUseFailure` |
| green | running a tool | `PreToolUse` |
| red | needs attention | `Notification` |
| bright red | asking your permission | `PermissionRequest` |
| bright cyan | speaking | mouth events |

While she speaks, speaking wins over the state zrb sends: the speaking clips play through the
whole reply, even when zrb says idle or thinking meanwhile, and she goes back to zrb's latest state
when she stops. Mouth events arrive a chunk at a time, so a pause shorter than 0.6 s between them
is still speech rather than a hand-off to idle and back. A new turn (`thinking` straight after
a reply) stops her mouth at once.

One exception: a run zrb starts inside another one — its memory reviewer, a sub-agent, a skill — is
not your turn. zrb marks those events, and they are skipped here; without that the glow and the
caption would sit on thinking after a reply, for as long as nobody spoke.

Also, always:

- **Her face** — she blinks every few seconds, and her eyes are on you (the camera) the way real
  eyes are: small jumps, a glance away now and then, more of them while thinking, fewer while
  speaking. A soft smile every 25–50 seconds and after finishing a task.
- **Her body** — each state loops its own animations, falling back to the idles (see
  [Animations](#animations)). The first run of a conversation plays a clip from `greeting/`, one of
  them at random; later turns do not greet again.
- **Her mouth** — follows the loudness of the speech in 40 ms steps, windowed across the chunk
  boundaries of the stream, so it ends when the voice does. She nods slightly while speaking. This
  needs a voice zrb plays itself (piper, openai, gemini): `say` and `termux` play the audio
  themselves, so zrb never sees it. The mouth still starts slightly ahead of the voice, because zrb
  reads audio ahead of playing it.
- **Emotion** — with zrb's emotion on (`ZRB_LLM_EMOTION_ENABLED=true`), zrb opens each reply with an
  emoji and she shows it for 6 s with the matching VRM expression (`happy`, `sad`, `angry`,
  `surprised`, `relaxed`). Your own emotion is not shown: her reply answers it.

The mouth, the blink and the smile need the model's `aa`, `blink` and `relaxed` expressions. A model
without them still nods while speaking.

## Her tools

zrb gets these, all auto-approved. The actions and models are read on every call, so new ones work
without restarting zrb.

| Tool | What it does |
| --- | --- |
| `AvatarListActions` | Every clip she can play, by pool, with what it looks like and how long it takes. |
| `AvatarAction` | Plays one once, alongside her words: an action by name (`Greeting`, `Goodbye`), or any clip by `pool/name` (`thinking/Thinking`). |
| `AvatarPose` / `AvatarRest` | Moves her body itself, with no animation file — a gesture, hands, head, posture or single joints, at part or full strength — for a few seconds, or with `seconds=0` until `AvatarRest` lets go. The server keeps a held pose, so a window that reloads comes back in that posture. |
| `AvatarBlink` | A blink or a wink she chose: `eyes="both"`, `"left"` or `"right"`, `seconds` 0.08–2. Nothing automatic calls it. |
| `AvatarFace` | A feeling on her face on purpose: the five presets, or one of five blends no model carries as a shape. Fades after six seconds. Nothing automatic calls it. |
| `AvatarAutonomy` | What she is willing to do on her own, and says so (see [Her own choices](#her-own-choices)). |
| `AvatarLook` | Shows zrb her window as you see it — her pose and expression from your side, plus what she is doing and which part of her you are looking at. It sees only her window, never your screen, and needs a model that reads images (or `ZRB_LLM_MULTIMODAL_MODEL`). |
| `AvatarListModels` / `AvatarModel` | Which avatars exist, and switching every open window to another one. |
| `AvatarStatus` | What the face last reported: whether anyone is at the desk and how that was decided, the camera, the avatar, the music. For asking again mid-turn. |

**What `AvatarPose` takes.** Prefer a **gesture** when one fits: `wave`, `bow`, `nod`, `shake`,
`shrug`, `explain`, `think`, `shy`, `offer`, `self`, `peace`, `thumbs-up`, `cheer`, `stretch`,
`clap`, `point`, `salute`, `facepalm`, `heart`, `listen`, `mouth-cover`. A gesture is a whole body
tuned to read on
any model — including its eye contact and the places its hands rest — and anything you name beside
it overrides that part. Name only the joints that matter; the clip goes on breathing the rest, and
naming every joint gives a statue, not a person. A call that names nothing poses nothing and answers
with this table instead: every place, every joint the numbers go on, and the range each one is held
in. The tool's own description carries only what a call needs to be made, because that description is
read before every request; the ranges are paid by the call that poses.

**And what it took.** A pose's answer is not only the receipt: each pose is sent with a nonce, the
page applies it on its next frame and reports what it read — a gesture written out as the joints it
became, every joint in the words it was asked for, held within its range the way the page holds it —
and the tool says that back, as in `The page took gesture wave; right hand wave; head tilt-left;
spine bend 0, turn 0, side -3; for 5 s; on <model>`. The first page to answer a pose is the one the
tool hears from, so two open windows cannot swap accounts mid-sentence, and the model named is the
window whose body the numbers describe. When no window answers within 0.3 s the answer says so,
because a pose that reached no page looks exactly like one that did. A pose that came out as another
one is then something the model can read.

- **Each hand to a place** (placed by IK, so it fits any model): `chest`, `hips`, `belly`, `chin`,
  `cheek`, `mouth`, `head`, `hip`, `forward`, `up`, `wave`, `wide`, `temple`, `forehead`, `ear`,
  `shoulder`, `waist`, `thigh`, `back`; a palm direction `front`, `back`, `in`, `out`, `up`, `down`.
  A placed hand's arm ignores `*_arm` and `*_elbow`.
- **Head and spine**: a head direction (`down`, `up`, `left`, `right`, `tilt-left`, `tilt-right`,
  `away`) or `[nod, turn, tilt]`, spread along the neck; a `neck` or `chest` turn to add one joint on
  top of that.
- **Posture**: `hunch`, `lean-forward`, `lean-back`, `stand-tall`.
- **Joint by joint**, in degrees, each held within a natural range: fingers (`fist`, `point`,
  `peace`, `thumbs-up`, `ok`, `open`, `relaxed`, or each finger's curl), wrists, elbows, arms
  (`[raise, forward]`), shoulders, spine, legs, knees, ankles, toes.
- **How much**: `amount` from 0.1 to 1 takes part of the pose and leaves the rest to the clip — a
  small nod instead of a whole one.
- **Her face is solid**: a hand aimed at her head stops at the head's surface, measured from the
  model itself (not a guessed sphere). It keeps the height and side you asked for and moves forward,
  so a hand at the mouth stays at the mouth instead of sinking into it.
- **Faces**: `pout` (angry and sad at half each), `smirk` (happy and angry), `worried` (sad and
  surprised), `delighted` (happy and surprised), `sleepy` (relaxed and sad), at `strength="soft"`,
  `"normal"` or `"strong"`.

Try one without zrb:

```sh
# a gesture, for five seconds
curl -d '{"type":"pose","gesture":"explain","amount":0.8,"seconds":5}' localhost:7777/event
# raw joints use the page's camelCase names
curl -d '{"type":"pose","rightHand":"chin","head":"tilt-left","seconds":5}' localhost:7777/event
# seconds 0 (or hold: true) keeps it until the release
curl -d '{"type":"pose","gesture":"think","seconds":0}' localhost:7777/event
curl -d '{"type":"pose","release":true}' localhost:7777/event
```

The page has to be open (`http://localhost:7777/`) for anything to move; the server only relays.

## Her own choices

Five switches she sets herself with `AvatarAutonomy`; `GET /autonomy` reports them.

| Switch | On by default | Triggers on |
| --- | --- | --- |
| `dance` | no | music playing (the watcher cannot tell a song from a talk, so this one has to be hers) |
| `blush` | yes | a close look at her, on an uncovered part |
| `emotion` | yes | the emoji zrb puts on her reply |
| `greeting` | yes | the start of a conversation |
| `cover` | yes | a look that turns into one she would rather not be seen by |

Four start on because they answer something you did; `dance` starts off.

- A switch she moves is written to `<home>/autonomy.json`, because a consent withdrawn tonight is
  not something tomorrow's restart should quietly restore.
- Only the switches she moves are written down, so a default can change later without a file that
  never mentioned a switch pinning the old one.
- `AvatarAutonomy(cover=False, seconds=600)` is the same switch with a lifetime: it holds for those
  seconds, is not written to the file, and then her standing answer is back — a no for ten minutes
  is not a no for tomorrow.
- This is not the same decision as `zrb-avatar music on|off` or `ZRB_AVATAR_TALK_FIRST`: those say
  what may happen, this says what she is willing to do.

### Answering a look she has refused

Off by default (`ZRB_AVATAR_REFLEX=on` turns it on). When the window reports a look she has said no
to — a close-up of an uncovered chest, hips or thighs, or her hips seen from below, which is what
`<name>.json`'s `covers` decides for the outfit she is in — she covers herself.

- She plays a clip from the folder made for what the look was at, and holds its last frame until the
  look stops: `cover/chest`, `cover/bottom` (hips or thighs), or `cover/all` for a look from below,
  which sees all of her at once.
- Nothing ships in those folders, because no source here may be redistributed. Put a VRMA of your
  own in, restart with `zrb-avatar`, and it answers the look it was made for.
- A folder with nothing in it falls back to `cover/all`, and then she simply stays in the idle she
  was already in — no fake posture.
- Her face blushes either way, as it does for any shy look.
- Anything zrb asks her to play takes over, and the cover ends there; it comes back at the next
  look.

Two properties worth knowing:

- **It does not need a reply.** The answer rides the view event the page already sends, so it holds
  when zrb is busy, out of tokens, or not running at all.
- **It is a refusal, not a lock.** The camera is still yours and you can zoom straight back in; she
  covers again. It answers the view you settle on rather than every notch of the wheel, because the
  page reports a view once it has stopped moving — which is also why it is not a twitch.
- `ZRB_AVATAR_REFLEX` is the machine's word on whether the reflex exists; `cover` is hers on whether
  she goes along with it, and a cover already up comes down the moment she withdraws it.

## Music, talking first, nudging

Three optional things she can start or join, none of them needed for the rest to work.

### Music

- When something plays music (a browser, Spotify, …) she dances with the `dance/` animations while
  idle. Anything zrb does takes over, and she goes back to dancing after.
- The server watches the system's media status: Windows' media controls (also from WSL),
  `playerctl` on Linux, or on macOS `media-control` (`brew install media-control`; it also sees a
  browser tab playing) and else Spotify and Music by AppleScript (which asks permission to control
  them the first time).
- Any playing media counts, a talk video too — which is why `dance` starts off and has to be hers.
- `zrb-avatar music on` / `off` decides it yourself, and that choice holds: the watcher goes on
  reporting and is ignored until `zrb-avatar music auto` hands the question back.
  `ZRB_AVATAR_MUSIC=off` stops the watching altogether.

### Talking first

Off by default. `ZRB_AVATAR_TALK_FIRST` takes any of these, comma-separated:

| Value | She speaks up |
| --- | --- |
| `idle` | after you have been quiet a while, during waking hours (8:00–22:00) |
| `camera` | when you sit back down after being away — whichever `ZRB_AVATAR_PRESENCE` mode is watching, a photograph or the clock |
| `view` | when you turn the camera to a close look at her chest or hips, or at her hips from below |

She never interrupts a running turn or her own speech, waits a cooldown between such turns, and
replies `…` (shown, not spoken) when there is nothing worth saying. Her face already shows surprise
and a blush the moment such a view settles, `view` or not.

### What is not here

Reminders on a clock — lunch, bedtime, anything the agent is asked to remember — are
[zrb-nudge](https://github.com/state-alchemists/zrb-nudge)'s: its own JSON file, `AddSchedule` and
`RemoveSchedule` for the agent, and a trigger that reads the file. This package knows whether
someone is at the desk, which is what a reminder is worth checking against before it is said: a
nudge turn asks for `AvatarStatus` first and stays quiet when nobody is there.

## What she knows

Always on, unlike talking first: whatever the camera, the avatar and the music last reported is
written down whether or not she is allowed to speak, and one line of it goes in front of every turn.
`AvatarStatus` answers the same thing mid-turn.

- **One loop for all of it.** A view turn, a returning-you turn and an idle turn share one gate
  instead of keeping three copies of it, and it runs beside her turns rather than inside one: a
  reply she is in the middle of does not blind her, and a poll that fails leaves the last answer
  standing instead of reporting an unknown avatar and silence.
- **Someone at the desk** is decided only when `ZRB_AVATAR_PRESENCE` says so, and by the means you
  choose: `size` takes a photograph, whose light every look switches on and whose JPEG size stands
  in for a face; `idle` reads how long since the keyboard or mouse last moved, which lights nothing
  and needs no photograph (on WSL that is the Windows session's own clock). Both are guesses, so
  the line reports them as guesses and never claims to have seen a face; with `off` nothing looks.
- **What the window holds outlives a restart.** The camera's angle is the page's, remembered between
  visits, and a page that loads says the framing it came back to once — as a *replay*, which fills the
  view in and leaves the count where it was. So a zrb that restarted, or a server that started after
  the page did, opens on the framing she is actually shown in rather than on `camera: nothing reported
  yet`; and nothing moved for it, so a replay is never a turn (`view` above) and never a look her body
  answers.

## Who moves her

Every movement comes from somewhere, and the order matters: a held pose outranks an animation, an
animation outranks the loop, and her own consent outranks all of it — nothing below can put
something back that she has said no to.

| # | What you see | Who decided it | How to change it |
| --- | --- | --- | --- |
| 1 | a posture she keeps | `AvatarPose(seconds=0)` — hers, above the clips *and* above the dance | `AvatarRest`, or another pose |
| 2 | a posture for a few seconds | `AvatarPose(seconds=1..30)` | the same, timing out on its own |
| 3 | a cover she holds | a refused look and the `cover/` folders (`ZRB_AVATAR_REFLEX`) | the camera, `AvatarAutonomy(cover=...)`, a clip in the folder, or anything zrb asks her to play |
| 4 | an action, once | `AvatarAction`, `Greeting` at the start of a chat, or the clip an emotion carries | `AvatarAction` again; the loop returns after |
| 5 | the loop | the state zrb is in (`thinking`, `tool`, `attention`, `speaking`), else `dance` while music plays **and** she consents, else `idle` | the state comes from zrb; `zrb-avatar music on\|off` and `AvatarAutonomy(dance=...)` decide the dance |
| 6 | her mouth | the voice zrb is speaking with | the speech backend |
| 7 | her expression | zrb's emotion for a reply (if `autonomy.emotion`), else the clip's own | `ZRB_LLM_EMOTION_ENABLED`, `AvatarAutonomy(emotion=...)` |
| 8 | a feeling she chose | `AvatarFace` — nothing automatic calls it | it fades after six seconds |
| 9 | a blink or wink she chose | `AvatarBlink` — nothing automatic calls it | it ends on its own (0.08–2 s) |
| 10 | a blush, and a surprised face | the view — a close look at an uncovered `chest`, `hips` or `thighs` — and `autonomy.blush` | the camera, the model's `{"covers": ...}` notes, `AvatarAutonomy(blush=...)` |
| 11 | gaze, blinking, the small smile, breathing | `js/expression.js` and `js/alive.js` themselves, always — except where the blink above is holding her lids | — |

The loop under all of it keeps breathing: a pose names only the joints it means, and everything else
goes on moving, which is what keeps a held pose from looking like a statue.

## Animations

Every `<pool>/<name>.vrma` (VRM Animation) in the animation folders loads when the page starts. The
pool — the subfolder — says when it plays.

| Pool | Plays |
| --- | --- |
| `idle/` | Loops while idle, and for every state with no pool of its own. |
| `thinking/`, `tool/`, `attention/`, `permission/`, `speaking/` | Loops in that state. |
| `dance/` | Loops instead of `idle/` while music plays. |
| `actions/` | Once, on `{"type": "action", "value": "<name>"}`, then back to looping. |
| `greeting/` | Once, when a chat starts (and the `greeting` switch is on), then back to looping. |
| `cover/chest/`, `cover/bottom/`, `cover/all/` | Once, and its last frame is held until the look stops: the answer to a look she refused. |

`greeting/` and the three `cover/` folders ship empty — a folder you cannot see is one you cannot
put a clip in — and are created on the first run.

**Asking for a pool, not a file.** `zrb-avatar action greeting` (or `action cover/chest`) asks for
the pool: one of its clips plays at random, mirrors included. zrb's own `AvatarAction` asks for a
clip, so it takes a full path (`cover/chest/Hug`) or an action's short name. `greeting/` plays
`actions/Greeting` as well, the name the README used to ask for; a `cover` folder with nothing in it
falls back to `cover/all`, and then to the idle.

**Any other pool** loads too, and plays once something asks for it (`zrb-avatar action <pool>/<name>`,
or zrb's `AvatarAction`).

**Nesting.** A subfolder's clips belong to the pool above it, as one group in the random pick:
`idle/calm/*.vrma` loops with the idles, as often as any one other idle; `actions/greetings/hi.vrma`
is the action `greetings/hi`. Overrides go by the whole path — your `actions/greetings/hi.vrma`
replaces only that one. A clip is always played by its full path (`thinking/Thinking`); an action's
short name (`greetings/hi`) works too, unless it is some other clip's full path.

**Adding your own.** Drop the file in — the folder is filled on the first run, so it is already
there — and restart so the window loads it (`zrb-avatar`); zrb's tools see it at once.

```sh
cp Wave.vrma ~/.zrb/avatar/anim/actions/            # an action
cp Hug.vrma  ~/.zrb/avatar/anim/cover/chest/        # a cover, for a look at her chest
```

- Yours replaces a shipped clip of the same `<pool>/<name>`, adds any new one, and every shipped clip
  you do not have still plays.
- A description, which `AvatarListActions` shows the agent, is read from the file's animation
  `extras.description` (optional).
- To take a clip out, delete it: that is recorded, so it stops playing and is not restored by a
  package upgrade. `zrb-avatar anim reset` is the way back.

**Within a pool**, clips play in random order with crossfades, picked by group — the first part of
the name before a `-` (`stretch-side` belongs to `stretch`) — so a family of clips comes up as often
as any single other one. A pool's own clip (`idle/Idle`) is where she rests: she comes back to it
after any other, and leaves it only now and then (30%). Every clip also plays mirrored, left and
right swapped, as `<name>-mirror` in its group, and an action plays mirrored half the time: a wave
with either hand.

**On top of whatever plays**: the head tilts while thinking, nods while speaking, the eyes follow
you, and the face shows zrb's emotion.

A file whose `VRMC_vrm_animation` leaves `specVersion` out is read as `"1.0"`, the version most
exporters mean, so clips from an older exporter still load; one that says `"0"` is VRM 0.x, in
centimetres, and is skipped with a warning.

### The shipped clips

| Pool | Clips |
| --- | --- |
| `idle/` | `Idle`, `IdleProud`, `AtEase` |
| `thinking/` | `Thinking` |
| `tool/` | `Interact`, `OpenPalm` |
| `attention/` | `OpenPalm` |
| `permission/` | `Yes`, `Nod` |
| `speaking/` | `Conversing` |
| `dance/` | `Dance` |
| `actions/` | `Death`, `HitChest`, `HitHead`, `Jump`, `JumpLand`, `JumpStart`, `PickUpTable`, `PlantSeed`, `PunchCross`, `PunchEnter`, `PunchJab`, `Roll` |

Every pool above except `actions` **loops** for as long as its state lasts, and that is what decides
whether a clip belongs in one: a crouch, a greeting or a roll is an action however good it looks
once. `thinking/Thinking` is `idle/Idle` byte for byte — stillness reads better than mime in the
state visited on every tool call, and a thinking gesture that repeats becomes a tic.
[PROVENANCE.md](PROVENANCE.md) records where each clip came from, and what was left out (a seated
clip, until the window has a chair).

### Where to get more

- **VRoid's official 7-motion pack** (show full body, greeting, peace sign, shoot, spin, model pose,
  squat), free on [BOOTH](https://vroid.com/en/news/6HozzBIV0KkcKf9dc1fZGW). Free to use, commercial
  use with the credit "Animation credits to pixiv Inc.'s VRoid Project", but its terms forbid
  redistributing the files, so keep them out of git.
- **Dances**: motion capture through `bvh2vrma`, e.g. the
  [AIST++](https://google.github.io/aistplusplus_dataset/) dance dataset (CC BY 4.0, credit needed)
  or the [CMU](http://mocap.cs.cmu.edu/) library (free). Mixamo's dances can be converted too, but
  its terms forbid sharing the files.
- **Mixamo** (FBX, "Without Skin"): `cd tools && npm install && node fbx2vrma.mjs <in.fbx>
  <out.vrma> ["what it looks like"]`. Mixamo's terms forbid sharing the files, so keep the results
  in your own folder.
- **Your own**: `tools/` converts glTF, GLB, VRM (`gltf2vrma.py`), Mixamo FBX (`fbx2vrma.mjs`) and
  BVH motion capture (`bvh2vrma.mjs`). `tools/README.md` says what each needs and what a clip has to
  get right; `node tools/vrma-info.mjs <file>` says what a loader makes of one. VRoid Studio also
  exports poses and animations as VRMA.

## Changing the model

Put any VRM file (VRM 0.x or 1.0) in `~/.zrb/avatar/models/` (or a folder in `ZRB_AVATAR_MODELS`) as
`<name>.vrm` and open it by name. No model ships with the package, so a fresh install has nothing to
show until you put one there. Model files are kept out of git (`*.vrm` is ignored).

- `zrb-avatar <name>` shows that model in the window it opens, and leaves the remembered choice
  alone.
- `zrb-avatar model <name>` (or zrb's `AvatarModel`) swaps it in every open window, in a second or
  two and without reloading, remembers it for windows opened later, and writes it to `<home>/model`
  so a restart no longer puts back the first name in the folder.
- Without a name, the window shows the first model alphabetically. `GET /model` says which one is
  chosen and which ones the open windows show.
- Nothing in the code depends on the model: the camera fits it, and the pose and idle come from the
  animations, which three-vrm retargets onto any VRM.

Where to get models:

- **[VRoid Studio](https://vroid.com/en/studio)**: free, for Windows and macOS. Make your own and
  export it as VRM. You own it, and it has every expression.
- **[VRoid Hub](https://hub.vroid.com/en)**: thousands of models. Only the ones marked downloadable
  can be downloaded, and each has its own conditions (avatar use, commercial use, redistribution,
  changes). Read them before you change or share the model.
- **[BOOTH](https://booth.pm/en/search/VRM)**: search for `VRM` and filter for free items. The terms
  are on each item's page, often only in Japanese.
- **[Open Source Avatars](https://github.com/toxsam/open-source-avatars)**: free VRM avatars with
  direct download links. The license is set per collection (CC0, CC-BY, …), so check it.
- **[OpenGameArt: VRoid Studio CC0 models](https://opengameart.org/content/vroid-studio-cc0-models)**:
  public domain sample models from early VRoid Studio.

Fan models of existing characters (Cortana, Kusanagi, and others) are fine on your own desktop, but
do not commit or share them.

## The window

### Using it

- **Move**: drag her. **Close**: Alt+F4 on Windows, Cmd+Q on macOS.
- **Talk**: tap the talk button. On a page it is along the foot with the rest; in the window it is
  placed beside her feet, on the side of her that is on the screen, and it moves only when she has
  moved far enough to matter. One tap opens the microphone and the next ends what was said into it;
  the page says `starting…` while the browser is handing it over, so a tap is never a tap that looks
  like it did not land. It was a press and a release until a phone showed the cost of that on
  2026-11-29: about a second to hand over a microphone, and a finger lifted inside that second
  cancelled the start.
  Her voice has its own button beside it: the first press is the gesture a browser wants before any
  sound at all, and it then stays on until you turn it off — tapping the talk button never turns it
  back on, so a muted window stays muted. It is one page's at a time: the same press takes her from
  the page that had her, whose row then reads `speaker elsewhere`. The window also always shows what
  she is doing, and the buttons for the camera and the screen's own light.
- **Keys**: click the window first, then press — a browser gives no microphone and makes no sound
  until the page has been touched, and a key pressed into a window that never had focus is not
  heard at all. The page lists these keys along its bottom edge. The camera's angle is remembered, and
  a page that loads says it again to the server, so zrb still knows what the window holds after either
  one of them restarted.
- **Clicks** go through the see-through window to whatever is behind it, except on her and on its own
  controls (Windows and macOS). Linux cannot pass the mouse through, so the whole window takes clicks
  there.

| Key | What it does |
| --- | --- |
| `m` | Microphone and speaker at once: zrb hears this device, and her voice comes out of it. Again turns both off. |
| *talk* | The talk button, and what it does follows how zrb listens. Hands-free (`/handsfree`): the page listens on its own whenever zrb reads the microphone, and the button only reads `listening…` — except after a reload in a browser that wants one tap before it starts a microphone, when it reads `tap to start listening` for that tap. On demand (dictation on, hands-free off): a tap sends zrb its recording command (`/voice`, or the first of `ZRB_LLM_DICTATION_COMMANDS`) as `/voice start <tap>` and opens the microphone in the same press; the next tap, or a pause, ends the recording (a recording already running is joined rather than commanded, and if the tap's recording still stands 2.5 s after the page stopped — nothing was said, or `ZRB_LLM_DICTATION_SILENCE` is longer than the closing silence — the page sends `/voice stop <tap>`; a page closed mid-tap sends that stop as it goes, and a stop that reaches zrb before its start makes the start do nothing). No dictation in zrb: `voice off`. Her speaker is not touched by it. On a page it lies along the foot with the others, in the window they are stacked beside her feet. |
| *speaker* | The button beside it: her voice on or off on this page. Her voice is one page's at a time, so a press here takes her from the page that had her, whose row reads `speaker elsewhere`. The press is the gesture a browser wants before any sound at all, and it stays on until you turn it off. It is not remembered: a window that reloads, or one opened tomorrow, comes back silent until somebody presses — a remembered switch would claim her out of a hand that never pressed — and a page in a browser that will not run sound without a press reads `tap for speaker` until the next tap. |
| `c` | Allow this page's camera, so zrb can ask for a photo by name (`/photo phone-back`, `zrb-avatar frame`). The hint then reads how many cameras it found: the press is a grant, not a stream. It is also the camera button, on the page and in the window, and a second press there takes the names back. A camera the browser still grants is offered again after a reload; one a hand took back stays taken back, per device — the phone and the laptop each keep their own. |
| `c` | Allow this page's camera, so zrb can ask for a photo by name (`/photo phone-back`, `zrb-avatar frame`). The hint then reads how many cameras it found: the press is a grant, not a stream. It is also the camera button, on the page and in the window, and a second press there takes the names back. A camera the browser still grants is offered again after a reload; one taken back stays taken back. |
| *type* | A page's box along its bottom edge: a line typed there is a message to zrb, sent with Enter, and it arrives as a turn. It is a textarea, so a long thought wraps; Shift+Enter is a newline. It is how a phone talks to her with no terminal in reach. |
| ← → | Orbit around her. |
| ↑ ↓ | Orbit over her head or under her feet, all the way round. |
| Shift+↑ / Shift+↓ | Move the camera's focus up or down her body (to her face, say). |
| `+` / `-` | Zoom in or out (0.5× to 8×). |
| `0` | Reset the camera. |
| *drag* | One finger on her orbits, the same steps as the arrow keys; two fingers pinch her bigger or smaller. In a browser the mouse does the same; in the window a mouse press on her moves the window instead, so dragging never turns her. The canvas refuses the browser's own scroll and zoom, so the page cannot move under the drag. |

### Sizing

She keeps her size from every angle. In the app she stands 45% of the screen tall at zoom 1, and the
window grows and shrinks to fit what her clips can reach (a jump, outstretched arms, a dance that
wanders) from the current angle and zoom — up to 0.8 of her height (and half the screen) wide and
85% of the screen tall; past that a wandering clip is cropped. Its bottom-right corner stays put.

The window is sized by the page it shows, which may be a server named on the command line, so the ask
is clamped: the window never grows past the work area of the display it is on, never leaves that
area, and a page from another origin cannot size it at all.

A display can also go away under it. Unplug the monitor she was carried to, or shrink the display she
is on, and the coordinates the window holds can name somewhere no screen holds — which used to take a
relaunch to undo. She is now put back on the display nearest where she was, shrunk to fit it if need
be, and only when her own middle is on no screen at all: a window pushed up until nothing but its
caption row still shows counts as stranded, because the window being visible is not her being visible.
Plugging a monitor in, or the dock coming and going, never moves a window that is already where you
put it.

### Running by hand

What `zrb-avatar` does, per platform:

```sh
zrb-avatar serve &                                                                          # the server
/mnt/c/Users/$USER/AppData/Local/zrb-avatar/zrb-avatar.exe rem </dev/null &>/dev/null &!      # Windows, from WSL
open -n -a zrb-avatar --args rem                                                            # macOS, installed app
~/zrb-avatar/app/node_modules/.bin/electron ~/zrb-avatar/app rem                             # Linux, or any OS from source
```

The window takes a model name (`rem` or `rem.vrm`; without one, the first model alphabetically) and
optionally another server URL (`http://localhost:7779`). Start the Windows build detached as above,
or zsh stops it ("suspended (tty input)"). Instead of the app you can open
`http://localhost:7777/?model=rem` in a browser: the same page, but not see-through or always on
top.

## The desktop app

Each [release](https://github.com/state-alchemists/zrb-avatar/releases) has a zip per platform:

- **Windows** (`zrb-avatar-win32-x64.zip`): unzip into `%LOCALAPPDATA%\zrb-avatar\`, so `zrb-avatar`
  finds `zrb-avatar.exe` there from WSL.
- **macOS** (`zrb-avatar-darwin-arm64.zip` for Apple silicon, `-x64` for Intel): move
  `zrb-avatar.app` to `/Applications`. The app is not signed, so clear macOS's block once with
  `xattr -dr com.apple.quarantine /Applications/zrb-avatar.app`.
- **Linux** (`zrb-avatar-linux-x64.zip`): unzip anywhere and set `ZRB_AVATAR_APP` to its
  `zrb-avatar` program. On Wayland (GNOME), a window cannot keep itself on top, so pin it by hand.

To build it yourself:

```sh
cd app
npm install
npm start                                   # run from source
npm run pack:win                            # or pack:mac / pack:linux -> dist/
cp -r dist/zrb-avatar-win32-x64 /mnt/c/Users/$USER/AppData/Local/zrb-avatar
```

If GitHub downloads are slow, prefix the build with
`ELECTRON_MIRROR=https://npmmirror.com/mirrors/electron/`, then check the zip in `~/.cache/electron`
against GitHub's `SHASUMS256.txt`.

## Configuration

### Environment variables

The zrb-side names follow zrb's `CFG.ENV_PREFIX` (`ZRB` by default). The server and the `zrb-avatar`
command run without zrb, so their names are fixed.

| Variable | Default | Read by | What it does |
| --- | --- | --- | --- |
| `ZRB_AVATAR_TALK_FIRST` | empty (never) | `zrb_init.py` | What may start a conversation: any of `idle`, `camera`, `view`, comma-separated. |
| `ZRB_AVATAR_VIEW_COOLDOWN` | `30` | `zrb_init.py` | Seconds between turns `view` starts. It skips the waking hours and the long cooldown of the others: it answers what you just did. |
| `ZRB_AVATAR_PRESENCE` | `off` | `zrb_init.py` | How to tell whether you are at the desk: `off` (nothing looks), `size` (a photograph, whose light every look switches on) or `idle` (the time since the last keypress or mouse move — no camera at all). `ZRB_AVATAR_TALK_FIRST=camera` needs one of the two. |
| `ZRB_AVATAR_PRESENCE_INTERVAL` | `5` | `zrb_init.py` | Seconds between looks with `ZRB_AVATAR_PRESENCE=idle`. A reading costs a number, not a photograph. |
| `ZRB_AVATAR_PRESENCE_SECONDS` | `300` | `zrb_init.py` | Seconds without input that still count as being at the desk: reading a page is being here, a lunch break is not. |
| `ZRB_AVATAR_REFLEX` | `off` | `config.py` | Answer a look she has refused: a close-up of an uncovered chest, hips or thighs, or her hips from below — she plays a clip from `cover/` and holds its last frame until the look does. `off` says nothing. |
| `ZRB_AVATAR_MODEL_SECONDS` | `5` | `zrb_init.py` | Seconds between asking the server which avatar is showing and whether music plays, for the line she knows. |
| `ZRB_AVATAR_IDLE_MINUTES` | `45` | `zrb_init.py` | Quiet minutes before `idle` speaks. |
| `ZRB_AVATAR_COOLDOWN` | `1200` | `zrb_init.py` | Seconds between conversations she starts herself. |
| `ZRB_AVATAR_PROACTIVE_PROMPT` | `Say something short and natural only if it is worth saying; otherwise reply exactly {nothing_to_say}` | `zrb_init.py` | The instruction added to a turn she starts, after the situation it answers. `{nothing_to_say}` is the one placeholder it reads; an empty value asks for nothing at all, so a white-labeled avatar can ask for another voice. |
| `ZRB_AVATAR_AWAKE_HOURS` | `8-22` | `zrb_init.py` | Hours the talk-first sources may speak (`idle`, `camera`, `view`). |
| `ZRB_AVATAR_CAMERA_INTERVAL` | `20` | `zrb_init.py` | Seconds between camera looks; each one lights the camera. |
| `ZRB_AVATAR_CAMERA_PRESENT_BYTES` | `25000` | `zrb_init.py` | Photo size above which someone counts as present; tune it for your camera and room. |
| `ZRB_AVATAR_MOUTH_GAIN` | `4` | `client.py` | How wide the mouth opens for a given loudness: raise it if the mouth barely opens, lower it if it stays wide open. |
| `ZRB_AVATAR_SUBTITLE` | `on` | `client.py` | Caption under her in the window: the sentence she is speaking, one at a time, and — while she is not speaking — what she is doing (`(thinking…)`, `(working…)`, `(needs you…)`, `(waiting for your answer…)`), dimmed and in italics so it is never read as something she said. `off` sends neither; zrb's own terminal still shows the reply. |
| `ZRB_AVATAR_URL` | `http://127.0.0.1:7777/event` | `client.py` | Where zrb sends events. |
| `ZRB_AVATAR_TOKEN` | empty | server, `client.py`, `zrb-avatar` | The secret every request carries once something other than this machine can reach the port: `Authorization: Bearer <token>`, the cookie a first visit with `?token=` leaves, or `?token=` itself. Empty asks for nothing, which is what a server only this machine talks to wants. See [Reaching her from another device](#reaching-her-from-another-device). |
| `ZRB_AVATAR_HOST` | `127.0.0.1` | server | The address the server listens on. |
| `ZRB_AVATAR_PORT` | `7777` | server, `zrb-avatar` | The server's port (change `ZRB_AVATAR_URL` to match). |
| `ZRB_AVATAR_HOME` | `~/.zrb/avatar` | server, `zrb_init.py` | Your folder: models in `models/`, animations in `anim/`, and her own answers — `autonomy.json` (what she agreed to do unasked) and `model` (the model she last chose). |
| `ZRB_AVATAR_MODELS` | empty | server | More model folders, searched before `<home>/models`; separated by `:` (`;` on Windows). `~` is expanded. |
| `ZRB_AVATAR_ANIMS` | empty | server, `zrb_init.py` | More animation folders, searched before `<home>/anim` and the shipped ones. |
| `ZRB_AVATAR_MUSIC` | `auto` | server | `auto` dances while media plays — Windows' media controls (also from WSL), `playerctl` on Linux, or `media-control` (else Spotify/Music by AppleScript) on macOS; `off` only dances on `zrb-avatar music on`. |
| `ZRB_AVATAR_APP` | per platform | `zrb-avatar` | The program to open as the window, instead of the Windows build, the macOS app or Electron from source. |

`7777` is quad digits, easy to say and to type, and nothing is registered to it. It only has
to stay clear of zrb's web port, `21213`, and the board's `8765`. It is a default rather than
a decision: `ZRB_AVATAR_PORT` moves it, with `ZRB_AVATAR_URL` following.

### Reaching her from another device

The server listens on `127.0.0.1` and asks for no credential, because a request that arrives there
came from this machine. Put a phone or a proxy in front of it and that stops being true: anything
that can reach the port could switch her model, play a clip, put words in her mouth, or ask for a
picture of the window.

So a token guards it, and setting one is yours to do:

```sh
export ZRB_AVATAR_TOKEN="$(openssl rand -hex 16)"   # sixteen characters at least
# and put HTTPS in front of 7777 — `tailscale serve`, in front of the local server
```

Then open `https://<machine>.<tailnet>.ts.net/?token=$ZRB_AVATAR_TOKEN` once, on the phone. The page
trades the token for a cookie and redirects to the same address without it, so the home-screen icon
works from then on and nothing in the page has to know a token exists. Every other caller — zrb's
hooks, the `zrb-avatar` commands, the window this package opens — reads the same variable and sends
`Authorization: Bearer`.

**On the home screen.** The page installs as an app: the phone's menu offers *Install app* (Chrome) or
*Add to Home Screen* (Safari), and it opens with no address bar and no browser chrome over her. What
makes that work is `manifest.webmanifest` and the two icons beside it — her silhouette in the page's
own glow — served by the same process that serves the page. No service worker goes with it: nothing
here is worth caching when the page and its routes come from one process, and Chrome stopped requiring
one to install from the menu in 108.

**While the screen would sleep.** The screen is held on while she is in use — while her microphone is
open or opening, and while she is speaking — with the Screen Wake Lock, so a phone that dims
mid-answer does not take her voice with it. It is not held for the page as a whole:
a lit screen nobody is looking at is a phone found flat at noon. There is a fourth reason, and it is
yours: the `stays lit` button holds the lock for as long as it is on, off until someone asks for it and
kept in the page's own storage so the next visit starts where the last one ended. A reason is counted
rather than switched, so a download ending or a turn finishing never takes back a screen you asked for.
The lock is taken again when the page comes back to the foreground, because the browser drops it on the
way out, and it only prevents sleep — it cannot wake a screen that is already dark. A browser that
refuses it is a page that still works.

`ZRB_AVATAR_HOST` set to anything that is not loopback is refused at start without a token, and with
one shorter than sixteen characters. There is deliberately no flag that overrides that, for the
reason zrb's own web bind has none: an override is the thing somebody reaches for once, on a laptop,
and then forgets.

### The phone's microphone, speaker and camera

A page on the phone can be zrb's ears, its mouth, and one of its cameras: set
`ZRB_LLM_VOICE_REMOTE_URL` to the page's URL and zrb's dictation, its speech player and its camera
ask the page instead of this machine's own devices. With the camera left at `auto`, a name the page
lists is taken from the page, and the machine's own cameras stay candidates for anything else.

The page opens nothing by itself; a browser wants a gesture, and a prompt with nothing behind it
reads as a broken page:

- `m` gives it the microphone and starts her voice out of the phone's speaker; `m` again takes both
  back, so a page with the microphone off is not still asking for silence to play.
- `c` gives it the camera. A browser hides a phone's camera names until a page has been allowed
  one, so this is also how `/photo` comes to have a name to ask for; the status line says what it
  found, and the hint then says how many cameras are ready, but the camera itself is used only when
  zrb asks for a photo. It opens for one photo and closes again — a phone in a pocket is not
  filming — and a page that cannot take one says why, which is the sentence zrb repeats under
  `/photo`.
- *typing* (the box above the buttons) is the third thing a page gives zrb: a line typed there is a
  message, sent with Enter, and it becomes a turn as typing into the terminal does. A phone has a
  keyboard of its own, so this is how a hand with no terminal in reach talks to her; the line is cut
  to 4000 characters, and a newline inside it is joined rather than made into a second message.
  A line that is exactly `/clear` (or `/new`), `/plan` or `/compress` is not a message to the model:
  zrb runs it as that command, so a phone can start a new session or compress the conversation
  without a terminal. Any other command typed there — `/exec`, `/yolo`, `/load` — reaches the model
  as words, since a remote line may not run a shell command or loosen an approval. When the command
  was `/clear` the conversation sheet empties too: zrb's `PostCommand` hook posts
  `{"type": "session", "reset": true}`, the server drops its stored transcript and tells every open
  page with an empty `history` event. This needs a zrb that has `/clear`; an older one has nothing to
  clear and the sheet is left as it was.

A phone that dims its screen suspends the page's audio graphs rather than switching them off, so the
page asks both to run again when it is visible, and opens the microphone again if the device took the
track with the screen. Nothing is pressed on the way back: the switches were never turned off. Without
that, zrb went on reading a route nothing was feeding — a live, quiet microphone — until the page was
reloaded (measured on a phone, 2026-11-28).

Her voice is one page's at a time, and the page that takes it is the page whose `speaker` button was
pressed: a laptop can play her while the phone sits quiet, and a press on the phone moves her there.
The room is told, so the laptop's row reads `speaker elsewhere` rather than `speaker off` — no hand turned
it off — and that telling is what keeps the two pages from trading her: what a page does when its own
stream ends is ask for another, and a page left to find that out by itself would take her straight
back from the page whose button was just pressed. Asking for the stream is therefore not taking her,
and never was a press: `POST /voice` claims her or lets her go, `GET /audio/out?page=<id>` serves the
page that holds her and answers `409` to one that is here and does not. A page that merely reloads
claims nothing, which is why the switch is no longer remembered; a page whose tab closes lets her go,
since a closed tab cannot press its own off and every other page would otherwise be refused by it.
What the page that lost her had not played yet goes to the page that took her, so a sentence moves
with her instead of stopping in its middle, and a new sample rate ends her stream: the page that had
it connects again and reads the rate she is being made at, rather than playing the sentence at the
old pitch.

Two pages can be open at once — the laptop and the phone — and each one keeps its own camera names:
a photo is asked of the page that named the camera, and a page that answers "I have no such camera"
cannot become the answer while the page that does have one is still taking the photo. When both
pages report the same name — two tabs on one phone, or two machines with the same webcam — the name
is offered once per page as `back camera (<page>)` and asking for it bare is refused, saying which
pages claim it: a name two machines answer to would otherwise be a photo from whichever answered
first. A name only one page reports is offered exactly as it was.

### Which half lives where

This repository is the page and the routes it speaks: `Handler` in `zrb_avatar/face/http.py` hands
`/audio/in` to zrb's dictation, takes `/say` from its speech player and `/text` from the page's text
box, hands the typed lines on at `/text/in`, and answers `/frame/devices` and `/frame` for a camera
on the page. The browser end of those is `zrb_avatar/js/audio.js`, `zrb_avatar/js/camera.js` and
`zrb_avatar/js/typed.js`.

`POST /text` answers `204` only when a reader actually holds `/text/in`: with nothing reading — a zrb
without the typed reader in it, or no chat running at all — it answers `503` and the box keeps the
line, rather than accepting it into a queue nobody will drain. That is the difference between a
message that is waiting and one that never had anywhere to go.

Her voice has one holder, and the two requests that name it are a press and a stream: `POST /voice`
with `{"page": "<id>", "on": true|false}` takes her for that page or lets her go, and
`GET /audio/out?page=<id>` serves her to the page that holds her and answers `409` to a page that is
here and is not hers. The id is the page's own name — the one its camera report carries — so a page
that never pressed for her voice, and one that just lost it, are told the same way: ask for the
stream, and be refused.

Honouring `ZRB_LLM_VOICE_REMOTE_URL` is zrb's, and nothing here repeats that decision. zrb reads it
at `src/zrb/llm/contracts/util/face_server.py:57`, and three places act on it:

- `src/zrb/llm/presentation/dictation/microphone.py:127` — `open_microphone` returns the page's
  microphone before any stream of this machine's is opened.
- `src/zrb/llm/presentation/speech/pcm_player.py:335` — the player's output stream is the page's
  speaker, so the PCM a speech backend renders is posted to `/say`. Which stream to open is the
  player's, and a speech backend here returns its audio and nothing else.
- `src/zrb/llm/presentation/camera/backend/builtin.py:56` — `get_camera_backend("auto", …)` is given
  the page's cameras beside this machine's.

### What the page can do, and how it knows

The page's buttons that reach zrb are only worth pressing while zrb is on the other end of them, so it
is told. `{"type": "voice", "remote": bool, "listening": bool, "name": str, "mode": str, "talk": str}`
reaches every open page whenever any of it changes, and a page that connects later is told the same
thing.

| half | who knows it | when it changes |
| --- | --- | --- |
| `remote` | zrb, alone: its `ZRB_LLM_VOICE_REMOTE_URL` set and naming this server | `zrb_init.py` asks again every second, so `/set LLM_VOICE_REMOTE_URL http://127.0.0.1:7777` moves the page's voice onto it, and clearing it moves the voice away, without a restart |
| `listening` | this server: a reader is attached to `/audio/in` | the moment zrb's dictation opens the route or the route ends — hands-free holds it open, zrb's own on-demand recording holds it between its two presses, and with neither nothing reads it |
| `mode`, `talk` | zrb: how its dictation listens (`hands_free`, `on_demand` or `off`, from zrb's `get_dictation_mode`) and its recording command | `zrb_init.py` asks every second, so `/handsfree` moves the page within one; a zrb too old to say sends `""`, and the talk button stays the plain switch it was |

The talk button follows `mode` (see *talk* above; with no `mode` it offers a press only while
`listening`), and the speaker and camera buttons only while
`remote` — a camera zrb cannot ask for is a grant with nothing behind it, since `/frame` goes to the
server its voice names. The screen's switch asks zrb for nothing, so it is never disabled. A disabled
button keeps its place in the row and says why in its own label
("zrb can't hear you", "zrb isn't listening") rather than disappearing. Two consequences worth
knowing: the page cannot switch hands-free on by itself — that is `/handsfree` in the chat — though
on demand its tap sends the recording command through the page's text box; and a reader that has just gone is noticed at the next silence frame, so `listening`
can be up to fifteen seconds late turning off.

Whose her voice is reaches every open page too: `{"type": "speaker", "page": "<id>"}`, sent when it
changes and with an empty `page` when it is let go, and in the replay a page that connects gets. It is
information, not authority: a page that is reading her ignores it, because her stream ends when her
voice moves, and the `409` it is answered when it asks again is what stops it. A page acting on the
event instead would race its own press — a claim still on its way arrives after the news that ran
ahead of it, and the release sent on the strength of that news would take her from the page whose
claim did land. What the event is for is every page that is not hearing her: its row says
`speaker elsewhere` rather than `speaker off`.

A capture that names no device is this machine's camera even so — the presence photo at
`zrb_init.py:504` is taken that way — and only a named one is asked of the page, as in
`/photo back camera`. `src/zrb/llm/camera/backend/auto.py:23` is where that rule is written.

### A question on the page

A question can be put on the page and answered there, not only in the terminal. zrb posts it to
`/event`:

```json
{"type": "choice", "id": "q-1", "question": "Which branch?", "header": "merge",
 "options": [{"label": "main", "description": ""},
             {"label": "release", "description": "the one the app runs"}],
 "total": 2, "index": 1}
```

`question` and `options` are what a page needs. `header` is a short label above the question,
`description` sits under the label it belongs to, `context` is whatever zrb sent with the question
for the person answering it — shown quietly above the question, so a page needs no scroll back —
and `total` and `index` are 1-based so the panel can say "2 of 3" while zrb asks a run of them.
Every open page paints one button per option; a press posts the answer back by the id the question
came with, and takes the panel down first, so a second press cannot answer twice:

```json
{"type": "answer", "id": "q-1", "choice": "release"}
```

`zrb_avatar/zrb_plugin/choice.py` is what posts the question. `AskUserQuestion` asks whichever UI
zrb is running, and that module adds a UI whose only real part is the picker: the question goes to
the page, the terminal keeps its own dialog beside it, and the first answer ends the wait for both
— so a machine with no window open answers exactly as it did before. A question the panel cannot
put up is left to the terminal: several options at once (one press is one option), or none.

The answer is read back by id, `GET /choice?id=q-1`, which answers `{"id": "q-1", "answer":
"release"}` once a page has pressed and `404` while nobody has. It is read back rather than pushed
because the press releases the wait inside the server, and the asker is another process: `/posed`
carries a pose the same way. The last eight answers are kept, oldest forgotten first.

One question is pending at a time: a new `choice` replaces the pending one, and the waiter the
replaced one had is released with no answer rather than left asleep. An answer whose id is not
the pending question's is ignored and answered `204` — the same rule a stale view follows — and
so is an answer that arrives with no question pending. A page that connects or reloads while a
question waits is handed it again beside the conversation, since zrb is holding a turn open for
that answer.

A question that ends — answered on one page, or withdrawn — is sent to every page as
`{"type": "choice", "id": "...", "closed": true}`, which takes down the panel that question put up
and leaves a newer one alone. Two pages are normal (the laptop and the phone) and only one of them
can be pressed; a panel left up on the other would offer a press that answers nothing. Which option
was chosen is not sent to the other pages: that is between the page pressed and zrb. Posting that
same shape with an id is how the asker withdraws a question it has stopped waiting for — the
terminal answered first, or the turn was cancelled — and it leaves a question of another id alone.

Nothing here reads the question or judges the answer: which options to offer, and what a label
means, are zrb's. This side paints the panel (`#choice` in `zrb_avatar/face.html`, `showChoice` and
`answerChoice` in `zrb_avatar/js/main.js`) and keeps the pending question (`ask_choice`,
`answer_choice`, `pending_choice`, `choice_answer`, `wait_for_answer`, `close_choice` and
`withdraw_choice` in `zrb_avatar/face/events.py`).

### An approval on the page

A tool call that needs permission is a question with two answers, so it is put on the same panel
rather than a second one: `zrb_avatar/zrb_plugin/approval.py` adds an approval channel that asks
it.

```json
{"type": "choice", "id": "a-1", "header": "approval",
 "question": "Allow execute_shell_command to run?",
 "context": "command: rm -rf build\ncwd: /Users/go/zrb",
 "options": [{"label": "Approve"}, {"label": "Deny"}], "total": 1, "index": 1}
```

`context` is the call's arguments, one `name: value` line each, a string shown as itself and
anything else as JSON. They are shown and not stored: the question lives in the server's memory
for as long as it is open and never reaches the transcript, because the arguments are exactly
where a token or a key would be. The whole of it is cut at 1200 characters with a `…` that says it
was cut — a panel nobody can read on a phone is a press nobody can make — while the terminal's own
prompt still prints the call in full.

The press comes back as it does for any question, `{"type": "answer", "id": "a-1", "choice":
"Approve"}`, and the channel reads it at `GET /choice?id=a-1` and turns it into zrb's verdict.
Only `Approve` approves: `Deny`, an empty answer, and anything else deny, the last two saying what
was said. A page cannot approve a call by posting some other word, which is the same rule the
terminal channel keeps — a line that is not an approval is a denial carrying what was typed.

Two things answer at once, on purpose. zrb wraps a channel it is given with its terminal prompt
(`zrb.llm.engine.agent.run.setup`), runs both, and takes whichever answers first; the loser is
cancelled, and that cancellation is what takes the panel down when the terminal answered first.
When no face is running the channel raises, drops out of that race, and leaves the terminal to ask
alone — a machine without a window behaves exactly as it did before. The page is never the only
place the question is asked, and never the deciding one: it is one more hand on it.

### zrb settings it depends on

| Setting | Why it matters |
| --- | --- |
| `ZRB_INIT_MODULES` | Must include `zrb_avatar.zrb_init`; that is what turns the face on. `zrb_avatar/zrb_init.py` is all zrb needs. |
| `ZRB_LLM_EMOTION_ENABLED` | `true` makes zrb tag replies with an emotion, which she shows. Off by default. Needs a zrb with the `Emotion` hook. |
| `ZRB_LLM_SPEECH_BACKEND` / `ZRB_LLM_SPEECH_VOICE` (or `CFG.DEFAULT_LLM_SPEECH_BACKEND` / `_VOICE` in an init script) | The voice. For the mouth to move it must be one zrb plays itself (piper, openai, gemini), not `say` or `termux`. |
| `ZRB_LLM_SPEECH_PLAYER` | Leave it at `auto` (the default), with zrb's voice extra installed (`zrb[voice]`, for sounddevice): then zrb plays the audio itself and the mouth can follow it. `command` hands the audio to a player program, hidden from zrb. |
| `ZRB_HOOKS_ENABLED` | Must stay on (the default): the states and speech ride on zrb's hooks. |
| zrb's camera settings (`ZRB_LLM_CAMERA_*`) | Used by `ZRB_AVATAR_TALK_FIRST=camera` to take its photos. |

`zrb_init.py` owns zrb's speech (`enable_speech`), so other init scripts should only choose the
voice and not call `enable_speech` themselves; whichever script calls it last would win.

### Command line and URL

| Where | Option | Example | What it does |
| --- | --- | --- | --- |
| `zrb-avatar` | model name | `zrb-avatar rem` | (Re)starts the server and opens a window with that model; without a name, the first model alphabetically. |
| `zrb-avatar serve` | | | Runs the server in the foreground. |
| `zrb-avatar action <name>` | | `zrb-avatar action Wave`, `zrb-avatar action thinking/idea` | Plays an action once, or any clip by `<pool>/<name>`; handy for trying a new clip. |
| `zrb-avatar actions [pool]` | | `zrb-avatar actions idle` | Lists the animations by pool (or one pool, nested ones included), with how long each takes and what it looks like. |
| `zrb-avatar snapshot [file]` | | `zrb-avatar snapshot me.png` | Saves the window as you see it (default `zrb-avatar-snapshot.png`), and prints what she is doing. |
| `zrb-avatar music on\|off\|auto` | | `zrb-avatar music off` | Dance while idle, stop, or follow what the system plays again. The choice holds until `auto`. |
| `zrb-avatar models` | | | Lists the models, marking the one showing with `*`. |
| `zrb-avatar model <name>` | | `zrb-avatar model rem` | Switches every open window to that model, and windows opened later too. |
| `zrb-avatar dirs` | | | Lists the model and animation folders in search order, and what they hold. |
| `zrb-avatar anim` | `reset` | `zrb-avatar anim reset` | Lists the animation folder, with which clips are your own; `reset` puts the shipped ones back, keeping every clip you edited. |
| `zrb-avatar.exe`, the macOS app, `electron app` | model name | `zrb-avatar.exe rem` or `rem.vrm` | The model to show (letters, digits, `-`, `_`; `.vrm` optional). |
| same | server URL | `zrb-avatar.exe http://localhost:7779` | Another server than `http://localhost:7777`. |
| the page | `?model=<name>` | `http://localhost:7777/?model=rem` | The model, in a browser; this name wins over the remembered one. |
| the page | `?app` | (set by the app) | See-through background, dragging moves the window, no status text. |

`zrb-avatar init-path` is gone. It used to print the path of `zrb_init.py` for `ZRB_INIT_SCRIPTS`;
zrb imports the module now, so it writes the export line for `ZRB_INIT_MODULES` to stderr and
exits 2, leaving stdout empty.

Every command above is also a zrb task under `avatar`, once `zrb_avatar.zrb_init` is loaded as an
init module (see Quick start): `zrb avatar status` says what `zrb-avatar status` says, and the
arguments are named rather than positional — `zrb avatar model --name rem`,
`zrb avatar action --name Wave`, `zrb avatar actions --pool idle`,
`zrb avatar snapshot --file me.png`, `zrb avatar render --settings "idle_fps=15 sharpness=2"`.
A zrb task that cannot run fails the run, where the console command exits with the same message.

### Files and folders

Models and animations are looked up in folders, in this order; the first file with a given name
wins, so your own files override the shipped ones. `zrb-avatar dirs` shows the list.

| Kind | Folders |
| --- | --- |
| models | `$ZRB_AVATAR_MODELS`, `~/.zrb/avatar/models` |
| animations | `$ZRB_AVATAR_ANIMS`, `~/.zrb/avatar/anim`, the package's `anim/` |

The animations work the other way round from the models: **the first run copies the shipped clips
into `~/.zrb/avatar/anim`**, so the folder you can edit is the folder that plays.

- A copy follows the package only while it is still byte for byte what was copied: improve a clip in
  a new release and your untouched copy is replaced, while one you edited is left alone and reported
  as `kept … (edited)`.
- `.template.json` beside them records what was copied and from which version. A manifest that goes
  missing reads as "every clip is yours", so nothing is overwritten on the strength of a file that
  cannot be read.
- `zrb-avatar anim` shows the folder and which clips are your own; `zrb-avatar anim reset` puts the
  shipped clips back — including ones you deleted — while keeping what you edited.

| Path | Convention |
| --- | --- |
| `<models folder>/<name>.vrm` | A model, opened by `<name>`. Only files directly in the folder are served. |
| `<models folder>/<name>.json` | Optional notes about that model. `{"covers": ["chest", "hips", "thighs"]}` says what her outfit covers: a close look there is then not a shy one, and the camera's geometry alone — which knows nothing about clothes — no longer blushes at a hoodie. Without the file nothing is covered. |
| `<anim folder>/<pool>/<name>.vrma` | An animation; the pool (a subfolder, which may nest: `actions/greetings/hi.vrma`) says when it plays. See [Animations](#animations). |

### In the code

Constants and how each is overridden; edit the file only when no setting names it.

| File | Constant | Value | What it does |
| --- | --- | --- | --- |
| `js/main.js` | `IDLE_FPS` / `ACTIVE_FPS` | 30 / 60 (`zrb-avatar render idle_fps=N active_fps=N`) | Frames drawn per second. The active rate covers speech, gestures and pose changes, where a low one reads as stepping; the idle rate covers the breathing she does on her own, where it does not. |
| `js/main.js` | `SHARPNESS` | 2 (`zrb-avatar render sharpness=N`) | The pixel-ratio cap she is drawn at, 1 to 3. On a retina display 1 paints a quarter of the pixels and keeps the motion untouched, so it is the cheap way to leave her on screen on a busy machine. |
| `js/main.js` | `LOOK` | cyan, violet, green, red, bright cyan | The glow colour per state. |
| `js/framing.js` | default size | 60% of the screen | How big the app window starts, before zooming. |
| `js/expression.js` | blinking | every 2–6 s, 0.12 s long | How often and how long she blinks. |
| `js/expression.js` | smile | every 25–50 s for 3 s at 0.5; 2 s after a task | The soft `relaxed` smile. |
| `js/expression.js` | thinking tilt / speaking nod | 0.11 rad / up to 0.08 rad | How far the head tilts while thinking, and how it accents a phrase with the voice. |
| `js/expression.js` | emotion | 0.6 for 6 s | How strong and how long she shows an emotion. |
| `js/expression.js` | gaze | saccades every 0.6–3 s; glances away 18% (thinking 55%, speaking 8%) | How her eyes move around you, and how far the neck and head follow them. |
| `js/view.js` | `CLOSE` / `SHY` | under 0.6 of her height across / chest, hips, thighs | What counts as a close-up, and of what she is shy. |
| `js/blush.js` | `OUT`, `SIZE`, `LIFT`, `DOWN` | 0.3, 0.32, 0.01, 0.45 | Where the blush sits, in eye widths; nudge them for a model whose blush sits off. |
| `js/motion.js` | crossfade | 0.6 s loops (actions 0.3 s) | Blend time between animations; loops overlap their last quarter so neither freezes. |
| `js/motion.js` | loop speed | 0.9–1.1× (dances 1×) | Each loop plays a little faster or slower, so repeats never match exactly. |
| `client.py` | `MOUTH_STEP` | 0.04 s | Audio per mouth value; the values are windowed across chunk boundaries, so one value is one step whatever the chunking. |
| `zrb_init.py` | `AWAKE_HOURS` | 8:00–21:59 | When she may speak first. |
| `zrb_init.py` | idle check / away time | every 60 s / 5 min | How often `idle` checks; how long you must be away before `camera` greets you back. |
| `zrb_init.py` | `NOTHING_TO_SAY` | `…` | The reply she gives, unspoken, when nothing is worth saying. |
| `app/main.js` | window | 440×640, bottom right | Where the window starts; the page then sizes it to her. |
| `app/main.js` | on top | `screen-saver` level | Stays above full-screen windows too. |

## How it fits together

```
 zrb chat  ── POST /event ──▶  zrb-avatar server  ── page, models, animations, live events ──▶  window (face.html)
 + zrb_init.py                 (port 7777)                                                    in the app or a browser
```

zrb runs in WSL on Windows, but a window that stays on top has to be a Windows program. Windows can
reach a server in WSL (not the other way around in WSL's default NAT mode), so the server runs next
to zrb and the window connects to it.

| File | Role |
| --- | --- |
| `zrb_avatar/zrb_init.py` & `zrb_avatar/zrb_plugin/` | The zrb integration, loaded as the `zrb_avatar.zrb_init` init module: multi-version zrb shim (`compat.py`), speech wrapper (`speech.py`), pose vocabulary/receipts (`pose_spec.py`), ambient sensing & proactive triggers (`sensing.py`), the eleven `Avatar*` tools (`tools.py`), the page as a place to answer zrb's questions (`choice.py`), and the page as a place to approve a tool call (`approval.py`). |
| `zrb_avatar/client.py` | Sends events to the server: state and emotion from zrb's hooks, mouth openness from the loudness of the speech audio. Skips sending when the server is down. |
| `zrb_avatar/server.py` | The runnable face server (Python standard library only): `python3 zrb_avatar/server.py` and `zrb-avatar serve` enter here, and it composes the `face/` modules into `serve()`/`main()` while re-exporting their public names. |
| `zrb_avatar/face/` | The server's internals, one concern per module: `state.py` (mutable state and lock ordering), `policy.py` (autonomy and cover rules), `bus.py` (SSE fan-out), `catalog.py` (models and clips), `settings.py` (music, autonomy and model persistence), `capture.py` (snapshot and camera RPC), `events.py` (pose receipts, voice, view, choices and replay), and `http.py` (the request handler). They sit beside the focused helpers `config.py`, `assets.py`, `music.py`, `cameras.py`, `http_utils.py`, `auth.py`, `audio.py` and `typed.py`. |
| `zrb_avatar/face.html` | The page: its style and the three.js / three-vrm imports; the code is in `js/`. |
| `zrb_avatar/js/main.js` | Wires the frontend together: WebGL bootstrap, model hot-swapping, input listeners, SSE dispatch, and the adaptive-FPS render loop, delegating to focused UI/utility modules (`wake.js`, `loader.js`, `choice.js`, `hud.js`, `history.js`, `typed.js`, `desktop.js`, `camera.js`, `audio.js`, `audio_worklets.js`). |
| `zrb_avatar/js/clips.js` | Loads the `.vrma` animations as clips for the model. |
| `zrb_avatar/js/listen_mode.js` | What the talk button says and does in hands-free, on demand, or with no dictation. |
| `zrb_avatar/js/speech_hold.js` | Whether she is still speaking, held through the short gaps between mouth chunks. |
| `zrb_avatar/js/motion.js` | Which clip plays: the state's pool looping, actions once on top, a cover held at its last frame. |
| `zrb_avatar/js/alive.js` | The breathing and slow posture drift under every clip and pose, so a held body is alive. |
| `zrb_avatar/js/expression.js` | Her face: blinks, lip sync, eye contact, smiles, emotions and the five blends behind them, head tilt and nods. |
| `zrb_avatar/js/view.js` | What the user is looking at: the part of her at the middle of the window, from which side, how close. |
| `zrb_avatar/js/pose.js`, `pose_vocab.js`, `pose_math.js` | Her body moved by zrb (`AvatarPose`): gesture/joint vocabulary (`pose_vocab.js`), pure clamping/spring math (`pose_math.js`), and the 2-bone IK / head-collision solver (`pose.js`). |
| `zrb_avatar/js/blush.js` | Her blush, placed from where her blink and mouth move her face. |
| `zrb_avatar/js/framing.js` | The camera, and the app window's size: measures every clip's reach once, then frames it from any angle. |
| `zrb_avatar/commands.py` & `daemon.py` | What each `zrb-avatar` command does (the functions, and the error they raise), and background daemon management. |
| `zrb_avatar/__main__.py` & `tasks.py` | How it is reached: `__main__.py` is the console script (argv, printed text, exit codes) and `tasks.py` makes the same commands `zrb avatar` tasks. |
| `zrb_avatar/anim/` | The animations that ship with the package (`.vrma` files, by pool). |
| `app/` | The desktop window: an Electron shell (`main.js`) that shows the page see-through and always on top; `preload.js` lets that page size the window, and nothing else. |
| `tests/` | Modular `pytest` test suite (Python backend, HTTP/SSE, auth, CLI, daemon, zrb plugin, CI guards) and `tests/js/` Node.js unit tests. |
| `Makefile`, `pyproject.toml`, `.pre-commit-config.yaml` | SDLC tooling: linting (`ruff`/`flake8`, `node --check`), static type checking (`pyright`), formatting, pre-commit hooks, and test targets. |
| `zrb_init.py`, `.github/workflows/` | CI: lint, typecheck, Python/JS tests on every push and pull request, and an LLM code review (the repository's own `review` and `submit-comment` zrb tasks, in the root `zrb_init.py`) posted on pull requests. |

## Test

```sh
pip install -e ".[zrb,dev]"
make check                                  # lint + pyright + pytest + JS unit tests
pytest                                      # Python suite only
node --test tests/js/test_frontend.mjs      # JavaScript unit tests only
```

The test suite checks search paths and template seeding, HTTP/SSE event relay, Range/ETag caching,
audio/typed streaming, multi-page camera routing, remembered model & autonomy persistence, music
watchers, `Avatar*` tools and zrb compatibility, CI security rules, every shipped `.vrma` binary,
and JavaScript syntax and pure-module logic.

CI (`.github/workflows/test.yml`) runs `flake8`, `ruff`, `pyright`, `node --check`, `node --test`,
and `pytest` on every push to `main` and every pull request: Python 3.11–3.14 on Linux, and 3.13 on
Windows and macOS. On pull requests from a branch of this repository (not a fork), `code-review.yml`
also has zrb review the diff and post the report as a comment (`zrb submit-comment`, defined in the
root `zrb_init.py`); it needs the `OPENAI_API_KEY` secret (and optionally `ZRB_LLM_MODEL`), and
skips itself without it.

## Releasing

Bump the version in `pyproject.toml` and `app/package.json`, then push a tag:
`git tag 0.1.1 && git push origin 0.1.1`. `.github/workflows/release.yml` opens the GitHub release,
publishes the package to PyPI and attaches the app zips to it; the tag must equal `pyproject.toml`'s
version or the run stops before it publishes anything.

PyPI publishing is trusted publishing, so first add this repository, the workflow `release.yml` and
the environment `pypi` as a trusted publisher of `zrb-avatar` on pypi.org. Publishing by hand first
(`python -m build && twine upload dist/*`) is also fine: the workflow notices the version is already
on PyPI, skips that step and still releases the desktop app.

## Credits

The models used during development, not included: *ram* and *rem made in mexico* (Re:Zero fan models)
by pon3mx on [VRoid Hub](https://hub.vroid.com/en); search for them there. Ram: use, changes,
commercial use and redistribution allowed, no credit needed. Rem: the same but no commercial use.
Both have mouth, blink and emotion expressions. They are fan models of the Re:Zero characters, so
keep them on your own machine.
