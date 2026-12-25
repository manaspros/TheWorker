# The first start

25 December 2026. In `index.html`. Before and after: `screenshots/first-before-after.png`. All nine states: `screenshots/first-states.png`. All content is invented.

## What changed, and why I keep the new one

The old page was a form with three equal parts: the agent, the folder, the task. It began with a question, and it did not say what the app does.

The new page says it in one line: **"Hand over some work. Get it back done, and checked."** Below it, only one thing is large: a task that is already written. Enter starts it. Typing replaces it. What is ready takes two small grey lines.

I keep the new one for three reasons:

1. A person needs no idea of their own to begin. The first result is one press of a key away. Before, it took two clicks.
2. The line under the task says what Claude gets to see. So Enter is an easy yes, not a leap.
3. The first window already is the page of a chat. Only the parts around it are still missing. After Enter they fade in, and nothing has to change place.

The one moment of movement: the line draws itself through what was found and ends in the yellow point at the task. It takes about one second, and the task can be started before it ends. With reduced motion nothing moves. After Enter there is no show, only an answer to the key: the task slides 17 px out of its field and the page fades in.

## The states

| Address | What the person sees | Presses |
|---|---|---|
| `#first` | The promise, the ready task, three examples | Enter |
| `#first/start` | "Getting ready. The first time takes about 15 seconds, and you can write already." Enter works; the task then starts by itself | Enter |
| `#first/none` | "Which one do you use?" Claude, ChatGPT, or neither yet. The task can be written and started first | 3, then Enter |
| `#first/run` | "Working on it. You get it back checked." The page is around it now | 0 |
| `#first/result` | "Done, and checked. Nothing was changed.", the answer, the proof, one offer | 2 for both offers |
| `#first/fail` | "Something did not start. Your task is safe." Try again | 1 |
| `#first/fail-signin` | "Claude wants you to sign in again. Your task is safe." Sign in | 1 |
| `#first/fail-limit` | "Claude has a break until 14:00. Your task is safe." Yes, at 14:00 | 1 |
| `#first/again` | The page, with the cursor in the field and one line about what happened since | 0 |

The headline always says the state, in two lines and in the same place. So a person who reads only the largest words knows enough.

**The offers.** First "Do this every day?" with a time. After the answer, "Keep working when I close the window, and after I sign in to this computer?". A "No" becomes a small grey line that says what is true now, for example "It works only while this window is open, also at 18:00." Neither question comes back by itself.

**What I left out on purpose.** While the first task runs, the menu shows only that task and Settings. "Bots" and "Schedules" come with the next page.

## The three examples

| Button | Task | What Claude gets | The proof |
|---|---|---|---|
| What fills my Downloads? | "Look through my Downloads folder. Tell me what takes the most space, and what I probably don't need any more. Don't change anything." | Names, dates and sizes. No file is opened | The app counts files and size before and after, and adds up the numbers in the answer |
| What starts by itself? | "Look at what starts by itself when I turn on this computer. Explain each one in a sentence, and tell me which ones I could do without. Don't change anything." | The names of these apps | The same list before and after, and every app explained |
| Three easy dinners | "Plan three easy dinners for two, each ready in 30 minutes, with one shopping list for all of them." | Only this sentence | Every ingredient is on the list, and no dinner takes longer than 30 minutes |

They are different on purpose: one cleans up, one explains, and one needs nothing from the computer, for a person who does not want to show anything yet.

- **The app makes the lists, not the agent.** With only reading tools the agent sees no file sizes and no list of what starts by itself. A list from the app is also faster, costs nothing, and makes "no file is opened" true.
- File names can be private, and they do go to the maker of Claude or ChatGPT. That is why the sentence stands directly under the task.
- If Downloads holds fewer than about ten files, "What starts by itself?" should be the example that is ready.
- "Under two minutes" is my estimate. I did not run them.

## Counts

My own scripted walks, not user tests. The list of technical words has 32 entries, such as "agent", "command", "install" and "process", and the names Claude Code and Codex. The count before was made with my older list of 22, which had no "install". With today's list it would be 5.

| | Before | Now |
|---|---|---|
| Presses to the first task, Claude there | 2 | 1 |
| Presses to the first task, nothing there | 4 | 4 |
| Presses from the result to the end of both offers | not drawn | 2 |
| Technical words on the way, nothing there | 4: Claude Code, Codex, agent, sign-in | 1: sign in |
| Headline and line move after Enter | another page | 0 px |

Technical words by state: none in `#first`, `start`, `none`, `run`, `result`, `fail` and `fail-limit`. "Sign in" in `fail-signin` and after choosing an account; I know no plainer word. `#first/again` is the normal page, so its menu says "Bots" and "Schedules". "Claude" and "ChatGPT" are names and not in the count, but a person must know which one they use.

## What the app needs for each state

I did not check which of these the desktop session has already built.

| State | Needed |
|---|---|
| All | The window draws this page before the background program answers. The task text is kept on the computer from the first letter, so that a crash or a restart does not lose it |
| `first` | Which of the two programs is there and signed in. If that is unknown, treat it as ready and show `fail-signin` when it turns out wrong. A folder for new files, made at the first need. The two lists above, made by the app |
| `start` | The state "getting ready". A task that waits and starts exactly once, also if Enter is pressed twice |
| `none` | Open the maker's page for the program, notice by itself when it is there, start its own sign-in, notice the end of it. A way to the same for "Neither yet" |
| `run` | The steps in plain words from the running task, and Stop |
| `result` | The proof of each example as a check by the app: list before, list after, sums, shopping list. A schedule from a finished task, with a time. A yes for working in the background and starting after sign-in, and a note that both questions were answered |
| `fail` | Try the background program again with the same task. After a second failure the hint about a restart |
| `fail-signin` | Tell "not signed in" from other errors, start the sign-in, go on with the same task |
| `fail-limit` | The time when the plan is free again. If the maker gives no time, the headline must say "for now", never a guessed time. One start at that time |
| `again` | Skip the first start once a task was started or "Look around first" was pressed. Show the last known list at once, and what happened since the last visit |

## Not verified

- No real person has seen it, so "within three seconds" is a hope. It needs five people who have never heard of the app, and the question "What does this do?"
- The examples were not run, and their times, numbers and answers are invented.
- Chromium only, no Electron window. Selected text in the field looks a little different on each system.
- What the makers' own pages for getting the programs and signing in look like. A person will read "Claude Code" there, a name that this page does not mention.
