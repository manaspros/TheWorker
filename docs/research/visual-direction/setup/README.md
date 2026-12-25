# Setting up the app and a bot: mock-up

25 December 2026. Open `index.html` in a browser. It needs no network. Everything in it is invented: names, services, commands and numbers.

"Mock-up: all screens" (or `#map`) lists every screen. `?theme=light` is the light theme, `?size=a` the larger text, `?place=server` the hosted server. The look is the mix of the line and the sheets, in the denser size. Fonts: see `../round-2/FONT-LICENSES.txt`.

## What is in it

| Screen | Address |
|---|---|
| First start: agent found, app still starting, no agent | `#first`, `#first/look`, `#first/none` |
| Places, pairing, a new server | `#places-page`, `#places-page/add` |
| Bots, and a new bot that starts empty | `#bots` |
| Services: search, address, command, JSON, take over, failed test, program | `#services/local`, `#services/server` |
| Skills: a changed one, a new one | `#skills`, `#skills/tone` |
| How it works, code mode | `#how` |
| A program that stops and asks | `#stop` |
| People | `#people/local`, `#people/server` |
| Settings, last night | `#settings`, `#today` |
| Tray and notices, as pictures | `#tray` |

## Walks as three people

**These are my own walks, not user tests.** I wrote the page, so I know where to click. A script did the clicks at 1440 × 900 and counted them. It also collected the technical words in view at each step, from a fixed list of 22 (such as "tool", "command", "npx", "sign-in", "Codex"). Clicking into a field counts as a click. The counts end at the last click, with the result on the screen.

| Person and goal | Clicks before | Clicks now | Typed | Technical words before | Now |
|---|---|---|---|---|---|
| Designer: from no agent to the first task | 4 | 4 | 0 | 4 | 4 |
| Designer: give a bot the notes service | 7 | 7 | 2 (was 1) | 11 | 6 |
| Developer: take over 5 from Claude Code | 9 | 8 | 0 | 14 | 13 |
| Developer: repair the failed service | 4 | 4 | 0 | 11 | 10 |
| Developer: paste JSON with one program | 3 | 3 | 1 | 11 | 9 |
| Admin: a service with each person's own account, then a person | 12 | 12 | 2 | 11 | 10 |
| Admin: let this computer work for the server | 3 | 3 | 0 | 7 | 7 |

What these numbers do not contain: the real installer of Claude Code, and the real sign-in pages. Each of those is one click in the mock-up and more in life. If Claude Code is already there and signed in, the first task takes 2 clicks. "Take over 5" ends with 4, because one was already in the list. Two of the 4 need a sign-in, and each sign-in is 2 clicks.

**Worst step for the designer:** the Services page. It showed 11 technical words, "JSON" in the first field, and somebody else's broken service. Now the field says "Add a service: its name, or paste what you were given", and it still understands an address, a command and JSON. This second walk makes a new bot, which starts empty, so before and now are not quite the same task. Part of the drop comes from that.

**Worst step for the developer:** after each sign-in the next service had to be found in the list. The sheet now offers "Sign in to files next". That saves one click for every sign-in after the first.

**Worst step for the admin:** the pairing sheet, with 183 words in view. I left it so, because each sentence is a limit that protects the computer. It is the first page I would try with a real person.

**Mistakes the walks found in the mock-up:** a repaired service redrew the wrong sheet; "Bots" skipped the list of bots, so the first count was one click too low (the table has the right one); on a phone the sheets "Last night", "Agents", "Update" and "Code mode" could not be reached. All are repaired.

## The important sentences

**First start**
- "What should get done first? Say it below, and the agent starts. Everything above it is ready or can wait."
- "The app needs one agent to do the work. Claude Code or Codex. One is enough, and each needs an account with its maker."
- "Opens Anthropic's own sign-in. This app never sees your password."
- "New and empty. The agent starts here and asks before it changes files elsewhere."
- "You can write it now. It starts when an agent is ready."

**Places and pairing**
- "Let this computer work for the server? Your tasks on Shop team can then use your own Claude Code, your files and your programs."
- "Only your own tasks run here, never a colleague's."
- "Each task waits for your yes on this computer. The server can't say yes for you."
- "The server can't send commands. It can only ask for a task."
- "Files, conversations, keys and sign-ins stay here. The server gets the state, the final answer and which checks passed."
- "You can end this here at any time, also when the server is down."

**Services**
- Search result: "Its maker proved that notes.example is theirs. That does not prove that it is safe."
- Program: "It can do everything you can do here: open your files and this app's keys, use the internet, change things. Rules for the bot don't bind the program itself. Add it if you trust who made it."
- Program without a version: "No version is named, so tomorrow it could be another program. The version of today is 1.4.2."
- Failed test: "There is a website at this address, but no service for bots. Most of these addresses end in /mcp. Trying it changes nothing."
- Take over: "Claude Code keeps its own. Nothing there is changed." and "Sign-ins and keys are not copied. You sign in here once."
- Tools: "'Read' and 'Change' are the service's own words. A tool that it adds or changes later starts as Off."
- On a server: "Programs are not possible on a server. They run only on a person's own computer."

**Code mode**
- "The bot does several steps in one go and reads only the result, so long lists don't fill up the conversation."
- "'Ask first' still stops it before every such step." and "It reaches only the services of this bot. No files, no internet, no keys."
- Not measured: "Not measured for this bot yet. The numbers come from its own tasks, never from a promise."
- Stopped: "After your yes it goes on from here. What is done is not done again."

**Skills**
- "A skill is a written guide that the bot follows for one kind of work."
- "Our scan found nothing. That does not prove that it is safe, so read it."
- Changed: "The bot stays with 1.2 until you decide." and "The new last line makes the bot send something. Is that what you want?"

**Settings**
- "Away from 02:10 to 07:45. One missed schedule ran at 07:46."
- "Works while the computer is plugged in. A closed lid stops everything, and so does signing out."
- "Ends all running work. Closing the window does not."
- Locked screen: "Something needs you. Unlock to see it."

## What each screen needs that I did not find on the server

I looked at the web routes and the core on 25 December, while others were building. Some of this may exist by now.

| Screen | Exists | Missing |
|---|---|---|
| First start | `/api/engines`: found, version, signed in or not | Start an engine's own sign-in, open its install page, look again by itself, choose a folder, a task that waits for an engine, a page that shows before the server answers |
| Places | Sessions and members on each server | The list of places in the app, a separate session for each, "is this a worker server" for an address |
| Pairing | Tasks belong to a person | The whole runner: pairing code, orders, rules by folder kept on the computer, yes on the computer, ending it on either side |
| Services | Add by address, look, sign in, read the tools, allow / ask first / off with the approved version, new tools off, record of calls | Search beyond the four presets, reading JSON and commands, reading the files of Claude Code and Codex, a stored test result with time and answer, programs with an approved exact command, a fixed version and only named keys |
| Code mode | "Ask first" for a single call | The program runner, stop and go on once, the finished calls on the card, the switch for each bot, tokens measured both ways on the same tasks |
| Skills | List, approve, suspend, go back, scan, exact bytes (for the whole installation) | Search and add on the page, text and files on the page, difference between two versions, on or off for each bot, scripts that stay out until allowed |
| How it works | Name, instructions, engine, on or off | Save as a file without sign-ins, and open such a file |
| People | Members, roles, one-time invitation, remove | Who has signed in to which service, at a glance |
| Settings | Start by the system's timer and daily limits, both by command; limits for each task | Web routes for both, stay awake, notices, stop everything, update that waits for running tasks |
| Last night | Missed schedules in the history | The time away itself: when the computer went to sleep and came back |
| Tray, notices | Nothing on the server | Counts for the tray and one short text without private words for each notice. The rest belongs to the app. `harness/desktop` is being built now, and I did not read it |

## Decisions the owner or the builders should look at

- **What goes to the server.** `DESKTOP.md` lets chat texts go there. `local-and-hosted.md` advises to keep conversations on the computer. The mock-up follows the second, the more careful one.
- **A yes for each paired task.** The mock-up always asks. The research also allows a standing yes for work that only reads. That would save clicks and is not drawn.
- **How a tool starts.** `DESKTOP.md` says "off". `CONNECTIONS.md` says that on first adding, reading tools start as allow and the others ask, and only later ones arrive off. The mock-up follows `CONNECTIONS.md`.
- **When code mode is on.** A new bot starts with it off, because the research found that it can cost more with few tools.
- **The order Allow, Ask first, Off** is one choice for all reading tools and one for all changing tools. Single tools are one click deeper.

## Checked

- 189 screen states: 21 screens in dark and light at 1440 × 900 and 390 × 844, and in dark at 320, 720, 1280 and 1920 px and with larger text. No sideways scrolling, nothing cut off, no network use.
- Lowest computed text contrast: 5.04 to 1.
- Touch targets on the phone at least 44 px high.
- 86 behaviour checks with mouse, touch and keyboard (45 desktop, 41 phone): Escape, focus coming back, visible focus, broken JSON, a key that is not shown again, a server that refuses programs.
- Yellow is at most 0.14 % of the pixels on seven screens.

## Not verified

- No real person has used this. The click counts say nothing about whether people understand the sentences.
- Only Chromium was used. No Safari, no Firefox, no real phone, no screen reader, no Electron window.
- Nothing is connected: no real sign-in, test, program, skill or token was involved. The code mode numbers are invented.
- The time of the first start (about 15 seconds) comes from `desktop-shell.md`, measured there on one busy computer.
- The tray and the notices are drawings. Windows, macOS and Linux will show them differently.
- Making a new bot empties Services and Skills only. Its other pages still show some example content.
