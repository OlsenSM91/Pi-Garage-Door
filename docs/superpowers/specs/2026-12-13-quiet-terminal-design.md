# "Quiet Terminal" redesign with nerd easter eggs — design

**Intent.** Steven likes changing the look and loves the Matrix / Hackers / Star Wars; his wife uses
the app daily and shouldn't get a meme page. So: a calm, readable everyday UI with a terminal
flavor, and the nerd stuff hidden in easter eggs.

**Goals.** Restyle login, control and settings in the "Quiet Terminal" look (mockup approved):
near-black, monospace, soft phosphor green (#6ee7a0), `garage@home:~$` prompt header, big status
word (CLOSED/OPEN), round `[ OPEN ]`/`[ CLOSE ]` button, camera tile, footer "system nominal".
**Non-goals.** New features; changing auth, door, camera or alert behavior.
**Anti-goals.** An egg that touches the door button/status/camera, posts to Discord, blocks use,
or shows up uninvited (except subtle date-based color and rare rabbit).

**Approaches.** (1, chosen) restyle in place: new `static/app.css`, markup tweaks in
`templates.py`, new `static/eggs.js`, no build step. (2) SPA framework — adds a build chain to the
Pi for three server-rendered pages; rejected.

**Eggs (Steven's picks).**
1. Digital rain — type `neo`, or tap the prompt 7× → canvas code rain behind the UI ~8 s, fades.
2. White rabbit — ~1 in 20 page loads a 🐇 hops across the footer; tap → footer types
   "Wake up, <display name>…".
5. HACK THE PLANET — type `hacktheplanet`, or long-press the prompt (~1 s) → neon glitch flash 3 s.
6. Hacker handles — login as zerocool / acidburn / crashoverride (any case) shows
   "Nice try, <handle>." instead of the normal error; still a failed login, counted, alerted.
9. Bad feeling — door open ≥ 15 min: status subtitle "I have a bad feeling about this…"
   (`/status` gains `open_minutes`, from the monitor's open-since tracking; app only).
10. May the 4th — on May 4 accent turns lightsaber blue, May 5 red ("Revenge of the Fifth" in footer).
11. WarGames — idle 10 min (no input) → footer "Shall we play a game?" until next input.
13. DevTools greeting — console ASCII banner + "you're in the matrix now".

**Decided by me.** Reduced-motion users get a short fade instead of rain/glitch; system monospace
font stack, Google Fonts removed; all existing element IDs kept so app.js/tests keep working;
`theme-color` #07090a.

**Builder's calls.** Exact spacing, rain glyph set, glitch styling.
