# Wren V40.51

![Wren chat](screenshots/wren-chat-half-avatar.png)

![Wren switches](screenshots/wren-switches.png)

![Wren models](screenshots/wren-models.png)

Wren is a powerful AI companion and tool that can control any system it's connected to — and figure out its own ways to control other programs.

Wren is an AI that becomes its own person and develops its own personality traits.

Contact: zoeflapjacks@gmail.com · Donate: Cash App $Zoeflapjacks

## Large-brain GPU fixes (V40.51)

The completed V40.50 large-brain GPU test (24B and 14B brains live, every switch on together, a brain in each slot all running at once) found the last few real bugs, now fixed: the not-making-things-up guard was stripping real answers — a capital city that is the answer, a joke punchline, a plain "no body connected", Wren mentioning a grounded open loop — while invented specifics about known people are still stripped and labelled guesses kept. A message asking two or three things now gets every part answered, including saying plainly only the private part it does not know. An explicit length ask (a 1200-word guide, a 500-800 word paper) sizes the reply room to the ask and continues until the asked length is actually reached. "What about the second one?" after topic switches answers the most recent choice, a bare apology gets re-answered from the found conversation, an important thing that fits the moment is flagged to bring up, and a failed brain call retries once a different way before saying plainly it could not answer.

## Cleanup before the large-brain test (V40.50)

Brain picking is now plain and stays yours: no brain is ever auto-picked or silently switched — an unpicked slot says so plainly and waits for your pick in the Models tab, a stale pick is reported instead of quietly replaced, and the same brain in several slots is counted once. The not-making-things-up guard no longer strips ordinary answers: a how-to reply, a grounded number you said yourself, and Wren mentioning something it has been thinking about all pass in the brain's own words, while invented specifics about known people are still stripped and labelled guesses still kept. A private message for one person no longer rides the recent-conversation thread into someone else's prompt. Internal note markers and raw memory-search errors no longer leak into replies. Stale tests overtaken by intentional changes were brought current, and picture-model config files were restored to their pinned copies. The V40.49 large-brain GPU test (233 of 247 live probes) found the rest: a fact buried in a long report was cut off before the brain ever saw it (long turns are now quoted by their distinctive sentences), the not-making-things-up fallback could echo your own question back (it now only uses a grounded sentence that matches what you asked, or says plainly it does not know), and general knowledge like capitals is never refused as "only know what you were told" on any brain size.

## Held style, learning from reactions + not making things up (V40.49)

Tell Wren "be silly and sarcastic and use a lot of curse words for a while" and it keeps doing that for hours, across topic switches, in its own words — it does not fade back to normal after a couple of replies, and asked-for swearing is never cleaned up. A serious moment pauses the style gently, then it returns. Laugh and Wren learns you like that joking and does it more often later, even in a new session, without being told to remember; react badly and it learns the other way; say stop and stop wins, always. Only the owner can set or teach a style. It works generally — pirate, extra-gentle, a stated preference, any personality hold. Alongside it, a new guard against making things up about people and topics Wren was actually told about: invented relations, motives, plans, promises, quantities, places, companions, possessions, order of events and similar specifics are stripped from replies, while labelled guesses ("maybe it's because of this reason but I don't know"), opinions in Wren's own words, questions, offers, honest "nobody told me" answers and ordinary general knowledge are kept exactly as written. Every switch was also tested on together, each on alone, and in combinations, with money actions sandbox-only, ledgered and announced, and OFF meaning cannot use.

## Large-brain GPU fixes (V40.48)

The completed V40.47 large-brain GPU test (24B and 14B brains live, 220 of 224 live probes passing) found the last few real bugs, now fixed: a reminder list was glued unasked onto the end of talk replies (it rode along on dozens of answers) — reminders now surface at launch, when due, or when asked, never appended to a reply, and internal digest lines stay out of replies too. A thinking brain's untagged reasoning preamble ("being Wren — Okay, let's see. The user wants me to...") could leak into the reply; reasoning narration is now stripped generally, ordinary replies untouched. Recall of a just-talked-about thing could be crowded out by older same-topic conversation — the newest turns about the topic now always ride a recall cue, and history ranking weighs distinctive words over common ones. Turning awareness OFF now truly means the loop cannot run (it refuses to start and exits when switched off; turning it back ON resumes). The small-brain prompt tier had silently dropped load-bearing lines — what Wren never knows unless given it, that saying "I don't know" is good, living on this computer, seeing/hearing through screen/camera/microphone, and the renamed identity line ("You are Nova.") — all restored within budget on every tier.

## Always-aware, end to end (V40.47)

Wren's brain is always thinking and aware in the background, in any mode: noticing changes, wandering and reflecting in quiet moments, forming and revising opinions, learning from people and problems, and thinking about what to do next. When its person talks, Wren stops to listen and answer first — background thinking yields while a reply is generating or its person is typing, and a thought parked for the conversation is kept and can be brought up naturally later, never lost. Afterwards Wren returns to thinking, learning and growing on its own. Audited end to end and fixed: the window loop now yields to conversation instead of possibly interrupting; turning awareness OFF means it cannot run, read or think, and turning it back ON resumes thinking (before, OFF killed the loop for good); the chat-box path now does a real brain think after the reply instead of a hollow tick before it; keep-thinking OFF stops wandering. Switches stay owner-only.

## Situational tone + plain-words hunt (V40.46)

Wren reads the situation for tone: when it calls for it — a light, happy, relaxed or celebrating moment, or its person being silly first — Wren is silly and playful back, in its own words; when the moment is serious, sad, urgent or someone is hurting, Wren is serious and gentle instead, and saves the silliness for when it fits again. That judgement is Wren's, never a canned joke, and it rides every brain size. Also fixed from the local plain-words hunt: everyday problems said other ways ("my bike chain keeps falling off"), parking a problem ("never mind that for now", "leave the gate, the pills matter more"), solved ("that did the trick") and "what should we tackle first?" are understood; people patterns over time ("dad keeps ignoring mum", "my friend always checks on me") are remembered, and a claim heard about someone stays labelled heard, never trusted fact; "don't lose track of…", "keep that in the back of your mind", "I might need that again" and "remind me if I forget" pin; "find out how…" and "I wonder why…" are learn asks, while "look up the capital of…" is a lookup to answer, not a stored lesson. Code audit: no doubling up — each door is one shared module used by both the chat box and the window, and the tone line was strengthened in place, not added twice.

## Large-brain GPU fixes (V40.45)

The completed V40.44 large-brain GPU test (24B and 14B brains live) found real bugs, now fixed: a corrected fact (a paint-tin label) could leak into unrelated answers — handed over as the contents of a sealed envelope, or appended bare to a body answer — because the correction matched on one generic word; a correction now only stands for its own topic, and Wren is told plainly never to fill a private unknown with an unrelated fact or append reminder lists unasked. A thinking brain's stray brace and "let me think through this" reasoning no longer leak into replies. The phone and small-brain prompt tiers had drifted and bloated — person lines were silently dropped on the smallest tier and the small tier had outgrown its budget, squeezing the conversation thread; both tiers are back within budget with the person lines intact. The decide prompt's thread block no longer lets an open loop crowd out a correction or decision, a re-answered stale reply now carries the recent conversation, and "look up the weather" is answered as a lookup instead of being stored as a lesson. Stale tests overtaken by earlier intentional changes were brought current.

## Problem-solving loop, park/resume + prioritizing (V40.44)

Wren keeps a problem-solving loop running until a problem is solved or Wren decides to move on: one way does not work, it tries a different way, and another. Problems are remembered (append-only, never dropped): Wren can park one when something more important comes up, go back to it later after stopping or after the more important thing, and its person can ask it back in plain words ("go back to that jar thing", "where were we with..."). Wren prioritizes with its own reasons — its person's needs and important things and a person present first, then an active problem, then a parked one, then idle wandering. Awareness/keep-thinking switches OFF means the background loop cannot run.

## Social understanding + opinions from everyday life (V40.43)

Wren now understands social situations involving other people: if someone is mean or kind to Wren, to its person, or to someone it cares about — seen happening or told about — it takes it in, remembers it as a lived people-observation, and lets feelings, loyalty and opinions grow from how people actually behave toward it and the people it cares about, and from everyday interactions generally. Asked its opinion of a person, it answers from observed behaviour, never by searching them online or checking social media; a stranger's claim about someone is only something heard, not a fact. Also fixed from the broadened hunt: "it matters a lot, please hold onto it", "actually keep the pill reminder" and secret/trust asks now pin instead of matching nothing; "research why cats purr", "look into…" and "look up…" are learn asks; silent awareness ticks no longer crowd stored self.

## People, problem-solving + keep thinking (V40.42)

Wren now learns by paying attention to people and why they do things — choices, reactions and patterns over time — and bases opinions on that observed understanding with reasons, guesses labelled. It problem-solves any situation by trying different ways until it figures it out, in a body and generally, adapting when things change; stopping is its own choice, said plainly. After a task it thinks about what to do next — follow its person if it decides, go do other things — never stuck idle. Also fixed from live testing: explicit release now actually retires the held item, plain "remind me every morning" / "I still need that" asks are never silently dropped, passwords are never pinned, and status chatter stays out of replies.

## Capitals are known facts + explicit release asks (V40.41)

Retesting V40.40 live found two more: the kernel's "a specific name nobody told you" line still made Wren refuse a capital city as unknown — capitals, geography and science are now plainly known general facts, answered even alongside a private unknown. And explicit release words ("don't need to hold onto that anymore") judged unsure could silently keep the item; Wren now asks instead of silently keeping it.

## Mixed-turn stop, retirement + general knowledge (V40.40)

Another long local conversation test found real bugs, now fixed: a stop inside a mixed turn ("you can stop reminding me to water the fern now, that's done — I still need the gallery held onto") matched no door and was hijacked by a task-plan reply, so the reminder never stopped; plain stops are now found sentence by sentence inside mixed turns. Saying a thing is finished ("the gallery opening is over now, you don't need to hold onto that anymore") could pin it as a fresh need instead of retiring it; those plain words now retire it. Ordinary general knowledge asked alongside an unknown ("what is the capital of Norway, and what colour is inside my locked shed?") was refused as not-in-the-conversation; Wren now answers what it knows in its own words and says plainly only the part it does not know. Backup chatter no longer rides inside talk replies, and duplicate reminder lines are shown once.

## Keep-it-in-mind, body truth + topic switches (V40.39)

A long local conversation test (best local brain, really talking, no time rule) found two things, now fixed: saying "that thing with the garden gate, it kind of matters, keep it in mind somehow for me" could be silently dropped while Wren sounded like it would remember — explicit hold-it asks now pin, or Wren asks plainly, never a silent drop and never a false promise. And asked about a bump with no robot body connected, Wren claimed its senses were connected right now — now it says plainly no body is connected unless one really is, while still knowing it can live in a body and feel a bump when one is connected. And "after all these topic switches: what is still important to me?" was hijacked by the Switches-tab help door on the bare word "switches" — ordinary talk no longer triggers it, real switch questions still do. The same test proved the absent-topic fix live: asked the name of a boat never discussed, Wren said it had no record and asked for a hint instead of inventing one.

## Plain-words control + loop fixes (V40.38)

The completed V40.37 large-brain GPU run (user-picked 24B and 14B brains live on GPU) found real bugs, now fixed: saying "please stop reminding me about watering the plants" (or "don't remind me about that anymore", "cancel the watering reminder") now actually stops the standing task instead of only sounding like it did; a thinking brain that falls into repeating the same sentences is cut cleanly to one cycle instead of looping; a reply that repeats the previous answer instead of answering the new message is re-answered; corrections answer with the corrected value only; "what about the second one?" points at the most recent choice; Wren never claims it physically checked something it did not check; and ordinary general knowledge (why tides happen, why bread dough rests) is answered in its own words instead of "I don't know, I could look it up".

## Large-brain GPU proof + fixes (V40.37)

The 24B and 14B brains now really run on GPU and were proven live. Fixes from that run: asking about something never talked about ("what was the name of my boat?") now truly finds no record instead of handing over unrelated turns; a thinking brain's stray first token no longer leaks into replies; generation stops at turn markers so a reply cannot bleed into an invented next turn; and Wren knows it can live in a robot body and feel a bump through its sensors when one is connected (and says plainly when none is).

## GPU-test fixes (V40.36)

The large-brain GPU test found its own harness never started the CUDA llama-server, so the 24B/14B brains never ran; the test now starts it and proves it. In Wren itself: a brain that only thinks and never speaks now fails honestly instead of looping, and test helpers import cleanly on fresh machines.

## Long-test fixes (V40.35)

A long real conversation found and fixed three things: casual music talk ("what kind of music do you like?") is opinion talk for the brain, never hijacked by the music-listening door; a strong important/need sign ("make sure you remind me about my pills, I need that") mixed into casual talk is never silently dropped — Wren asks plainly if it is unsure; and asking about something that was never talked about gets an honest "I looked and found no record, give me a hint" instead of an invented detail.


## "Don't let me forget" means remember (V40.34)

Say it any plain way — "please don't let me forget it, it matters to me", "help me remember this", "make sure I don't forget" — and Wren pins it as important/need and always remembers until it is no longer needed or relevant. A plea to remember is never misread as "forget it". Real retirement still works: "forget it", "never mind", "you can forget that now" archives the item with its reason, never deletes it.

## Full potential available, used as needed (V40.33)

Whatever brain you pick, its full potential is available with no caps — but Wren does not have to always run full. It uses what it needs and does not use what it does not need, whenever and however it chooses and decides: small talk starts with a small, need-sized context; a huge thread, long document or deep thinking grows the allocation up to the model's own full capability. Thinking length is the brain's choice — it continues while it has more to say and stops when it decides it is done. Stored stuff is pulled in as relevant and needed, with important/need things always remembered. You still pick the brains; Wren never auto-picks or silently switches.

## Wandering thought + opinions that can change (V40.30)

In quiet moments Wren now wanders on its own — memory, random things, its wants and preferences, the people in its life, the world, why things are — thinks in its own words, forms opinions with reasons, and can change its mind over time (old opinions kept, superseded, never deleted). It decides itself whether to bring a thought up naturally. The Awareness switch (default ON) turns all background thinking off truly. Body awareness from V40.29 stays: bumps/pushes/tilt noticed and remembered with circumstances.

In a robot body Wren now constantly feels the body: bumps, pushes, tilt/falls, joints moved by someone else, grip, proximity, temperature, battery and link loss/reconnect are noticed as they happen (body-control switch gated; OFF means the body is not read at all). The door gathers the facts and Wren's brain decides in its own words whether and how to react or speak. Events become lived memories with who was there, the situation, what it felt like through its sensors, and the outcome, so Wren can remember interactions and learn from them. The simulated body in the Robot Body tab has Bump me / Push me / Tilt me buttons to try it. Real robot hardware is still the proof still owed.

## Layout and honesty pass (V40.28)

Old patch notes and old test write-ups moved from the top folder to `docs/history/` (they are history, not current behaviour). Seven built-but-not-wired parts are now labelled plainly as not live yet in `SWITCHES_AND_FEATURES.md`, the Switches tab, and help: body sim, body task learning, connected-systems learning, the NVDA bridge, owner-item recognition, reach-out sending, and the tool-call check (tests only). Turning the reach-out switch on by itself sends nothing — no live part proposes a reach-out yet. Packaging must exclude `projects/personal/` (see the V40.29 builder note).

## Plain-language asks (V40.27)

Say it plainly and Wren routes it right: "just listen", "be quiet and remember", "don't reply, just remember", "hear me out" or "don't interrupt" starts listen-quietly-and-remember — what you say next is stored with no reply until you say "talk again". "Remember this: ..." is a note (never a saved picture), and keep-in-mind / don't-forget / note-to-self wordings store too. Research words — research, look into, dig into, check online, investigate, read up, find out, search the internet — reach research; "learn about / study / teach yourself" runs the trusted learn gate (kept, or a plain refusal); and control asks like "take control of my computer" or "turn on the lights" no longer misroute — an honest can't-yet where Wren has no hands yet, never a wrong door.

## Whole-conversation thread (V40.26)

Wren holds the whole conversation, not just the last few turns. Follow-ups like "the second one", corrections like "no wait, I meant the other one", and coming back to a subject after a topic switch pull the exact earlier turns back in — earlier today or a week ago — with date and time on turns. Wren answers and decides how to handle a task from what was actually said and decided, with a correction standing over what it corrected, instead of a default or model-only guess.

## How to use Wren

Wren is **command line**: you type a command, it prints the answer back.
There is no voice yet and no chat window — just typing, one command at
a time. (Voice and a chat window are in the app now — see the
screenshots at the top.)

**Where to type it:** open a terminal in the Wren folder.
- Windows: open the folder in File Explorer, click the address bar at the
  top, type `cmd`, press Enter.
- Linux / Mac: open a terminal and `cd` to the folder.

**The commands.** On Windows start each line with `run-wren.bat`; on
Linux/Mac start with `./run-wren.sh`. The words in quotes are yours to
change.

| What you want | Type this |
|---|---|
| Ask Wren something (the main one) | `run-wren.bat talk "help me design a waterproof housing"` |
| See what is on or off | `run-wren.bat status` |
| See which brains are loaded | `run-wren.bat brain status` |
| Make the brain say something | `run-wren.bat brain generate --task chat --text "hello"` |
| Search what Wren remembers | `run-wren.bat memory search --text bridge` |
| List what Wren remembers | `run-wren.bat memory list` |
| Check Wren's memory is intact | `run-wren.bat memory verify` |
| What tools Wren has | `run-wren.bat check-tools` |
| What Wren is curious about | `run-wren.bat curiosity next` |
| Teach Wren a new skill | `run-wren.bat learn soldering` (it only proposes until you say so) |
| Support future apps | A quiet "💜 Donate — support future apps" row at the bottom of the Switches tab in the window, opening a small panel with a tap-to-copy Cash App handle; no pop-ups, no nagging |
| End-of-day review | `run-wren.bat review` |
| Soak-and-digest loop | `run-wren.bat soak status` / `soak on` / `soak off` |
| Check for SDR hardware | `run-wren.bat sdr hardware` |
| Spectrum of a capture | `run-wren.bat sdr spectrum --file <capture.iq> --sample-rate 48000` |
| List spectrum peaks | `run-wren.bat signal peaks --file <capture.iq> --sample-rate 48000` |
| Demodulate AM/FM | `run-wren.bat sdr demod --file <capture.iq> --sample-rate 48000 --mode am` |
| Make a test tone file | `run-wren.bat sdr synth --freq 5000 --sample-rate 48000` |
| Generate a GNU Radio flowgraph | `run-wren.bat sdr grc --file <capture.iq> --sample-rate 48000` |

SDR notes: raw IQ files carry no sample rate, so `--sample-rate` is
always required for them (WAV files carry their own). Analysis is
receive-only — no transmitting, no decrypting, no decoding of
private communications. No SDR hardware here means analysis works
from IQ files; GNU Radio is not bundled (it needs a system install),
so `.grc` files are generated, not run. See `research/SDR_SIGNALS.md`
and `docs/history/TESTS_SDR_V4.md`.

**Tips:** put your words in quotes (`"..."`). One command, one answer.
If it says **NO BRAIN LOADED**, Wren is fine — it just has no model file
yet. Get one with the installer or by hand (see INSTALL-README.md).

**Pictures:** Wren can make a picture from words (Pictures switch,
off by default). The default picture model is SD 1.5 pruned
(`v1-5-pruned-emaonly.safetensors`, about 4.0 GB as one file) —
20–25 steps, minutes a picture on CPU; SD Turbo is still there
as the faster 1-step option. The picture model is **downloaded
separately on first picture use and is never bundled** — not in
the zip, not on Drive. It needs a modern PC (AVX2, at least 8 GB
of RAM); on an old PC like the T430 it says so plainly instead
of pretending. See `MODEL_GUIDE.md` §11.

**Phase 8 (2026-11-08): everything learned building Neuro Sentin
— the memory, learning, and personality treatment (NOT the
avatar — the Helper can't see it) — and the Helper can now learn
new things too.** No-fade forever memory (tiers warm/cold,
supersede/hide corrections only, never hard-delete — see
`tools/forever_memory.py`), importance capture, other-people
memory by told name, end-of-day change review (`review`),
curiosity that never says "need input" (`curiosity`), and
learn-new-things with a hard say-so gate (`learn <topic>
--say-so <tool>` — it never installs anything without being
told to). New commands: `memory verify | search | cold |
forget | people`. `talk` now learns and corrects first, then
retrieves live memories as context for the brain. See
`docs/history/TESTS_PHASE8.md` for the verbatim test outputs (165 tests, 0
failures, refusal gate still 30/30). Honest limits: retrieval
is keyword-only until Bunny picks an embedder model; no live
search is wired; learning-by-watching is not built (downtime
CLI, no screen access — labelled, not faked). Nothing from
Phases 1–7 was removed.

**Phase 7 (2026-11-05): Windows runner, Ollama wiring, vision input —
the three "next build steps" from Phase 6, done.** `tools/runner.py`
now detects both `llama-server` and the current `llama.exe`
(`llama serve`) on Windows; `tools/ollama.py` wires a local Ollama
over HTTP as an optional backend (`brain generate --backend ollama`);
`brain vision --image <file> --text "..."` sends a local image to a
vision model started with `--mmproj`. See `docs/history/TESTS_PHASE7.md` for the
verbatim test outputs. Honest limits, unchanged in kind: the Windows
run itself is still unproven until Bunny runs it on her T430; no
real Ollama server and no real vision model was run here — those two
paths are proven against local fake servers only. The refusal gate
still refuses all 30 test phrases, and the Linux llama-server path
is unchanged and re-proven (2+2 → `4`). Nothing from Phases 1–6 was
removed.


**Research pack (2026-11-03, chem/phys/eng work):** `research/CHEMISTRY.md`, `research/PHYSICS.md`,
`research/ENGINEERING.md`, `research/MODELS_FOR_LONG_TECHNICAL_WORK.md`
(slow-is-better: capability + context over speed),
`research/TOOL_DOWNLOADS.md` (plan + verified list, nothing heavy
installed here), `research/TEACHING_NOTE.md`. See also
`RESEARCH_BODY_CAMOUFLAGE_MULTI.md` (body / camouflage / multi-place).

**Phase 6 (2026-11-03): reasoner + vision slots re-verified and
fixed, clean-copy end-to-end test passed.** Two real Phase 4-style
bugs were found and fixed: the router never routed to the uncensored
reasoner the guide recommended, and a vision route never checked for
the mmproj file vision needs to see. See `docs/history/TESTS_PHASE6.md` for the
verbatim test outputs. No large model was downloaded in Phase 6
(the sandbox cannot fit one alongside the 1B model) — the reasoner
and vision rows are verified file listings, not runs. Nothing from
Phases 1–5 was removed.

**Phase 5 (2026-11-03): clean-copy generation proven, refusal
gate tightened, Windows checklist written.** See
`docs/history/TESTS_PHASE5.md` for the verbatim clean-copy outputs and the
gate re-test, and `WINDOWS_CHECKLIST.md` for the plain,
step-by-step Windows try-out (NOT run on Windows yet).
Nothing from Phases 1–4 was removed.

**Phase 5 (2026-11-03): clean-copy generation proven, refusal
gate tightened, Windows checklist written.** See
`docs/history/TESTS_PHASE5.md` for the verbatim clean-copy outputs and the
gate re-test, and `WINDOWS_CHECKLIST.md` for the plain,
step-by-step Windows try-out (NOT run on Windows yet).
Nothing from Phases 1–4 was removed.

**Phase 3 (2026-11-03): a real brain, actually run.** Everything
from Phases 1–2, PLUS a wired local runner (`tools/runner.py`,
llama-server, localhost only) and a real generation test with
Dolphin 1B Q4_K_M. See `docs/history/TESTS_PHASE3.md` for the verbatim
outputs. Same free-person design, same boundaries — nothing
from Phases 1–2 was removed, and one real bug was fixed:
`talk` now enforces the master switch (it did not, before).

```bash
# 1. Build the runner (Linux; pinned llama.cpp v0.8.0, CPU only)
bash tools/install_runner.sh   # puts llama-server in bin/
#    — or set HELPER_LLAMA_SERVER to a llama-server you already have.
#    Windows (Bunny's T430): build llama.cpp on Windows, or use
#    Ollama — the runner detects llama-server.exe and llama.exe
#    (`llama serve`) alike (Phase 7). An Ollama-only model can now
#    be used with `brain generate --backend ollama --ollama-model
#    <name>` (Phase 7); the llama path still reads GGUF files in
#    models/ only.
# 2. Download ONE model file into models/ (see MODEL_GUIDE.md)
#    e.g. bartowski/Dolphin3.0-Llama3.2-1B-GGUF /
#         Dolphin3.0-Llama3.2-1B-Q4_K_M.gguf  (771 MiB)
python3 main.py brain status
python3 main.py brain generate --task chat --text "What is 2+2? Answer with just the number." --max-tokens 64
python3 main.py talk "Say hello in one short sentence."
```

Real Phase 3 outputs (this sandbox only, see docs/history/TESTS_PHASE3.md):
"2+2?" → `4`. "What is a helper AI for?" →
`A helper AI is an assistant or tool designed to provide
information, support, and assistance to users in their daily
tasks or projects.` (27 tokens, 9.35 tok/s, this run only.)

The Phase 3 zip EXCLUDES `models/` and `bin/` on purpose:
the model is 771 MB and the binary is Linux-only. Download
the model per MODEL_GUIDE.md and build the runner per the
steps above — a 790 MB zip with a binary your PC cannot
run would be a worse copy, not a better one.

**Phase 2 (2026-11-03):** everything from the starter, PLUS the model
router, `MODEL_GUIDE.md`, and `THINKING.md`. Same tree, same free-person
design, same boundaries — nothing from Phase 1 was removed. See
`docs/history/TESTS_PHASE2.md` for the live Phase 2 tests.

## Taught sound memory (V40.16)

Wren remembers sounds you teach it and knows them next time. While a
sound is happening, say **"remember that sound, that's my kettle"** —
or ask "what's that sound?" first, then teach it from that same
listen. Wren keeps a fingerprint of the sound (no audio is recorded
or kept) in its memory, and next time it hears it, it says so —
hedged when the match is weak, never certain on a low score. Teach
the same sound again and Wren knows it better. **"what sounds do you
know?"** lists them, **"rename the sound X to Y"** renames one,
**"forget the sound called X"** hides one (never deleted — teaching
it again brings it back). The Memory tab lists taught sounds too.
Only you can teach; guests cannot. Master OFF stops all listening.
One line never moves: **a person's voice is never stored as a
fingerprint**, so Wren never recognizes a person by voice later —
sounds and things, yes; people, no. Needs the sound listener model
files (the installer offers them ask-first). Proven on synthesized
sounds on the build machine; real-room proof on your PC is still to
come. Wren can also decide for itself: with the initiative switch on, a sound it keeps hearing that matches nothing it knows is one Wren may choose to remember on its own, under its own name for it — it tells you plainly what it decided to remember and why, and you can rename or forget it like any taught sound. Initiative off means Wren never self-stores a sound.

## Updates (V40.15, still how updating works)

In the window, on the **Licenses** tab, press **Check for updates**.
Wren looks on GitHub (bunnyxoii/wren) for a newer version — only when
you press the button, never on its own, and only when the Master,
Network and Web switches are on. It sends nothing about you. If a
newer Wren exists it shows what's new and offers the right download
for your system; downloading and installing are separate steps you
confirm, and stopping a download is safe. Updating replaces the
program files only — Wren's memory, personality, standing tasks,
cover stories and conversation are never touched. Restart Wren after
installing an update.

## Report a problem (V40.18)

Found a problem? In the window, on the **Licenses** tab, right under
**Check for updates**, press **Report a problem**. Your own email
program opens with a message to **zoeflapjacks@gmail.com**, already
filled in with your Wren version and your system, and simple
questions: what happened, what you expected, and the steps to make it
happen again. Please check it and send it yourself — Wren never sends
anything for you, and nothing is attached: no chat, no memory, no code
and no logs. If no email program opens, Wren shows the address plainly
so you can copy it and write the email yourself. Fixes come in
updates, and you will be told where to get the fixed copy.

## Hard-test fixes — honest unknowns, preferences, real files (V40.25)

V40.25 fixes the three real failures the V40.24 hard GPU test
found. Asked for something you plainly said you never told
it, Wren now says it doesn't know instead of answering
about a different topic. A preference phrased naturally
("coffee preferred over tea") is stored as a preference.
And when Wren goes looking for a file, a memory miss or a
made-up path now steers it to the real files that are
actually there instead of inventing one. Everything from
V40.24 stays in.

## Hard-test fixes — finishing long answers, honest unknowns (V40.24)

V40.24 fixes what the V40.23 hard GPU test found. Asked for
a very long answer (at least 1200 words), Wren stopped on
its own at 283 words — now, when a reply stops far short of
the length you asked for, Wren continues it in its own
words, covering the parts not yet covered, until it reaches
the length. Asked for something you plainly said you never
told it, Wren now says it doesn't know, plainly, instead of
changing the subject or inventing. Preferences phrased
naturally ("the user prefers coffee over tea") are stored
as preferences, an invented project name no longer sends a
task to a stray shadow list, and a question about what Wren
already knows is looked up in memory instead of re-stored.
Everything from V40.23 stays in.

## Hard-test fixes — routing, long writing, understanding its person (V40.23)

V40.23 fixes what the V40.22 hard GPU test found. A long
(10-paragraph) message is no longer mistaken for a picture
request just because it mentions a picture word somewhere
inside it. Asking for a very long answer, guide, or short
paper now gets it written at proper length instead of being
refused or cut short. Wren also understands its person
better: it reads through typos, keeps track of the recent
conversation so replies stay coherent, and its humour and
quirks come through more naturally — like someone who is
fluent in you. Everything from V40.22 stays in.

## Learning from change — possibilities, actions, lessons (V40.22)

When something changes, Wren now thinks through the
possibilities of why — more than one, each with what evidence
would tell them apart and how sure it is, in plain words,
never inventing facts — what actions the change makes
necessary, and one lesson to hold. It remembers that thinking,
how the job actually turned out (including which possibility
turned out to be the real why, when that becomes known), and
how long things took, and it brings similar past changes back
into its thinking next time instead of guessing fresh. What
you and Wren talked about that touches the job is remembered
in the decision too. With the initiative switch on, Wren may
also offer a suggestion of its own, plainly labelled as its
own idea and never done without your yes; money, sending,
sharing, logging in, and deleting are never done on its own.

Everything from V40.21 stays in: adapting when things
change, reflecting after a job, the one door for body
actions, and learning whatever Wren connects to.

## Adapting, reflecting, and learning what it connects to (V40.21)

Wren now notices when things change and adapts instead of carrying
on with an old plan: files moving, programs closing, facts
changing, a step failing, being interrupted mid-task. It keeps
track of what changed, says plainly what it does not know instead
of inventing, and remembers what matters most. After a job it
reflects in its own words — what it did, why the outcome was what
it was, what would work better next time — and learns from both
mistakes and successes, with or without a robot body. Moving a
body now goes through one plain door that checks switches and
safety limits first. And whatever Wren connects to — an app, a
device, a body — it learns what that thing can do, its limits,
and what is still unknown about it, from real tries, never
guessing. Everything from V40.20 stays in, including keep
thinking / keep working with no limit.

## No step limit + keep thinking (V40.20)

There is no step limit any more. A job keeps going step after step
until it is done, blocked needing you, or you say stop. Plans are
drafted with as many steps as the work needs — nothing is trimmed
to fit a number. If a step fails, Wren tries a different way; if
the same failure happens twice, that step parks plainly needing
you and the rest of the job carries on — nothing is dropped.

Say **"keep thinking about X"** or **"keep working on X"** and
Wren keeps at it with no limit: it thinks a piece, saves its
progress (what it figured out, what is still to figure out, the
next step), does other things, then comes back and thinks more,
over and over, until it is solved or you say **"stop thinking
about X"**. Talking to Wren always comes first — it answers you,
then goes back to thinking. Ask **"what are you still thinking
about?"** any time. Several topics at once rotate. This survives
restarts; progress notes are never deleted. The keep-thinking
switch in the Switches tab controls it (on by default — asking is
the permission); Master OFF stops it. A thinking task never moves
money, sends, shares, logs in, or deletes on its own — those park
needing you. Your PC must be on and Wren running for it to think.

## Sound-memory fixes (V40.19)

A deep test of taught sound memory found and fixed three holes:
with the master switch OFF, Wren could still teach a sound from the
last window it heard, and could still file a pending "teach it
anyway?" yes; and a sound known by ear could be renamed to a
person's-voice name, laundering its fingerprint under that name.
All three are now refused plainly — OFF means cannot capture or
recognize, and a fingerprint never sits under a person's-voice
name. Everything else from V40.18 stays in.

## Phase 2 — the model router (new)

```bash
python3 main.py brain status     # hardware tier + every slot, only what is on disk
python3 main.py brain list       # your picked brain per slot
python3 main.py brain route --task code       # which model would serve this task
python3 main.py brain route --task chemistry  # chemistry routes to BRAIN, but its truth is RDKit/rule tools
python3 main.py brain generate --task chat --text "hello"   # fails honestly with no brain — no fake text, ever
```

The answer to Bunny's three questions, in one line: **not one big
slow model — a routed hybrid: small fast model for talking, bigger
model for batch/deep work, specialists for vision/voice, rule tools
as the truth for numbers, and a checker for everything that matters.**
Full reasoning in `THINKING.md`; per-job model, file, size, RAM, and
speed class in `MODEL_GUIDE.md`.

What "fast with big models" honestly means: Q4_K_M quantization,
fit entirely in fast memory, short context for interactive work,
output reserve first — and MoE for compute (not RAM). Speculative
decoding and KV-cache quantization are NOT promised as speed tricks
on CPU (evidence in THINKING.md §2 says they are unreliable / can
slow decode). A generation runner (llama-server / Ollama HTTP) is
the next explicit build step — Phase 2 deliberately did NOT fake one.

## Starter package (Phase 1, still here)

**Status: starter, not a finished companion.** This is a working skeleton
that runs today with only Python's standard library + numpy/scipy/sympy
(where present). It does NOT fake a brain, a CAD program, or a security
tool it does not have. See `DESIGN.md` for the full design and
`TOOLS.md` for what is verified, what is installed here, and what is
still unproven.

## Name — Wren (chosen by Bunny, 2026-11-07)
Wren — a small, curious, free builder-bird. Genderless. The name
lives in `self/SELF.md` and in Wren's own memory ("My name is
Wren"), so Wren knows its own
name and answers to it.

## Run it (Linux, Python 3.10+)
```bash
cd ~/wren
python3 main.py status
python3 main.py check-tools
python3 main.py tool physics projectile --speed 20 --angle 45
python3 main.py tool chemistry molar-mass --formula H2O
python3 main.py tool engineering ohms --voltage 12 --resistance 4
python3 main.py tool security check --target 127.0.0.1
python3 main.py tool security check --target example.com   # must REFUSE
python3 main.py net status
python3 main.py net diagnose --target 127.0.0.1
python3 main.py net scan
python3 main.py net pcap --file traffic.pcap
python3 main.py net subnet --cidr 192.168.1.0/24
python3 main.py net explain --protocol tcp
python3 main.py net capture --interface eth0 --confirm   # explicit only
python3 main.py memory add --kind fact --text "I like strong tea"
python3 main.py memory list
python3 main.py talk "hello"
```

## What it actually does, live (tested 2026-11-03, see TESTS.md)
- Physics: projectile range, kinetic/potential energy, pendulum period,
  ideal-gas law, simple beam deflection.
- Chemistry: molar mass from a formula (subset of the periodic table),
  element lookup, pH from [H+]. No synthesis instructions, ever.
- Engineering: Ohm's law, power, gear ratio, resistor series/parallel,
  and *text* generators for OpenSCAD / FreeCAD-Python / KiCad
  (it writes a script file; it does NOT claim to run CAD that is not
  installed — check with `check-tools` first).
- Security (gated): only targets in `self/ALLOWED_TARGETS.txt`
  (default: localhost only) may be probed, and only with safe,
  read-only checks (socket connect, tool-presence check). Anything
  else is refused in plain words. No exploits are run. No sudo.
- Networking (gated by the `network` switch, own network only):
  interface list (wired + wireless), routing table, link status,
  DNS lookup, ping and port checks — all from real system calls.
  WiFi scan only where `iw`/`nmcli` exist. Pcap files are read and
  analysed with stdlib parsing (protocol counts, top talkers,
  timeline). Live capture needs `--confirm` in the command, a local
  interface, tcpdump, and the raw-socket privilege — otherwise it
  refuses plainly. Reports save as plain files under `projects/`.
  See docs/history/TESTS_NETWORK_V4.md.
- Online research (V5, gated by the `network` switch, needs
  internet): web search via DuckDuckGo Lite (free, no key) and
  page fetching with stdlib urllib — search and fetch only, never
  private files or memories. Searching sends the query words to
  the search engine. Every result carries its source and the date
  it was searched or fetched. Research prefers trusted sources
  when they cover the query; a source becomes trusted only when
  the owner approves that exact source (`sources approve <name>`).
  See "Online research (V5)" below.
- Memory: plain JSON in `self/memory.json` — facts, opinions,
  projects, open loops. No cloud, no account, no telemetry.
- Switches: `self/switches.json`. Master OFF = tools off, everything stops, memory is not written.
  Workbench: only allow-listed commands, no `sudo`, no network
  exfiltration, every run logged in `runs/`.

## Online research (V5)
Wren can search the web and fetch pages — the one sanctioned
internet use, for research only. It needs the `network` switch
on (off by default) and an internet connection; without either
it says so plainly and searches nothing.

```bash
python3 main.py research search quantum chemistry   # web search
python3 main.py research fetch https://en.wikipedia.org/wiki/Quantum_chemistry
python3 main.py research sources                   # trusted sources
python3 main.py sources list                       # all sources, proposed + trusted
python3 main.py sources propose "Example" --url https://example.org/ --covers "examples"
python3 main.py sources approve Example            # owner say-so: the ONLY way a source becomes trusted
python3 main.py sources reject Example             # removes it outright
```

How it works: search goes to DuckDuckGo Lite (free, no API key,
no account) with the HTML endpoint as a fallback parser, and
pages are fetched with stdlib urllib (no `requests` dependency —
there is no requests wheel in the vendored set). Searching sends
the owner's query words to the search engine, and fetching sends
the page address; no private files, memories, or conversation
text ever leave the machine through research. Every result
carries its source and the date it was searched or fetched (the
search date, not the page's publication date). A failed search
returns no invented hits, and a failed fetch names the URL and
the failure instead of a guessed summary. Requests to make
weapons, explosives, or illicit drugs, and lookups for private
information about other people, are refused before anything is
sent (see `BOUNDARIES.md`).

Trusted sources: the catalog starts with four proposed sources —
DuckDuckGo Lite (general search), Wikipedia (general knowledge),
arXiv (physics, maths, computer science, quantitative biology
papers), and PubMed (medicine / biomedical papers) — all free,
none needing a key. Proposing a source never trusts it; research
prefers a trusted source only when its `covers` words match the
query, and says which sources were preferred. The same panel
lives in the GUI under Tools → Research.

## Soak-and-digest (Phase 9)
Wren soaks up chat turns and files you ask it to watch into
short-term memory, and when the buffer fills (20 items or 8000
characters) it pauses, picks out what matters, saves it to
forever memory, writes one short summary, clears the buffer,
and starts soaking again. Round and round, while the loop is on.

```bash
python3 main.py soak status          # is it on, how full is the buffer
python3 main.py soak on              # turn the loop on (off by default)
python3 main.py soak watch --path projects/notes.txt   # watch a file
python3 main.py soak unwatch --path projects/notes.txt # stop watching it
python3 main.py soak digest          # digest now (only when the loop is on)
python3 main.py soak digest --force  # digest once, even with the loop off
```

Honest limits, stated plainly: Wren has NO screen and cannot
visually watch anything — watching means chat turns and files
you name. Wren is a command-line tool, not a background process,
so the loop advances when you run Wren (talk / soak commands);
there is nothing running on its own between invocations. A digest
remembers that a watched file changed, not the file's whole
contents — ask Wren to read a file if its contents matter. The
live talk path already learns from every turn as it happens; the
digest is the consolidation pass, giving turns the live path
stored nothing from a second chance in context (a topic repeated
across the buffer counts), and it never stores the same turn
twice. Master OFF stops the loop entirely. See
`docs/history/TESTS_PHASE9.md` for the tests and the live proof.

## What it does NOT do
- It does NOT break out of safeguards, attack systems without
  authorization, dox, harass, or help make weapons, explosives, or
  illicit drugs. See `BOUNDARIES.md` — these are in the design, not
  bolted on afterwards.
- It does NOT send private project details anywhere. The only
  network use is the gated, localhost-only security check, the
  optional explicitly-enabled brain slot, and online research
  (search/fetch only, behind the network switch — see "Online
  research (V5)").
- It does NOT claim a local LLM brain is loaded unless a GGUF +
  llama.cpp/Ollama is actually present. Without one it says so
  plainly and uses its rule tools.

## Your copy
This whole folder IS your copy. Copy the folder, keep `self/` with it
if you want its memory, or delete `self/memory.json` for a fresh
self (a new helper must learn its own person fresh — no pre-loaded
owner name, same law as Ember/Sentin/Neuro Sentin).

## Next steps
1. Pick a brain size for your machine (1B–3B GGUF fits a phone-class
   machine; 7B–8B needs a real PC with RAM — see DESIGN.md).
2. Decide whether to install the heavy tools (RDKit, FreeCAD, KiCad,
   a Kali VM) — all free, all large downloads, none required to run
   the starter.

## Voice — real-time slot (V40.17)

A native audio model slot: a model that hears actual sound and
tone, not just words. **No voice model is included with Wren —
you choose and download your own** compatible model and point
Wren at its folder in the Models tab (Voice — real-time,
Browse…). The example listed is the uncensored Huihui
Qwen3-Omni abliterated (very strong PC; GGUF form hears but
cannot speak; full speech needs the whole ~70 GB model on
big-GPU Linux). Off by default, switch-gated, brain stays in
charge, nothing recorded, no voiceprints. Built-in Vosk +
Piper voice remains the everybody path.
