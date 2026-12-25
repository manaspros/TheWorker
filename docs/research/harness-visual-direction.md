# A visual direction for the chat page

25 December 2026. This document has three rounds. **Round 3 is the current one: a mix of A and C.** All content in the mock-ups is invented.

**Open [round-2/index.html](visual-direction/round-2/index.html). The mix is first, then A, C and B. The mix alone is [d-mix.html](visual-direction/round-2/d-mix.html).**

# Round 3: the mix of A and C

The owner said two things about round 2: "Ya this good just too much zoom", and then "i liked the a and c mix is good i liked the a scole". The last word can mean scale or scroll, so the mix takes both from A.

- **From A:** the line down the conversation, with times, points, the loop for a rewind and the dashed yellow part to what comes next. Also the font, the sizes, and how text fades under the header.
- **From C:** the sheets at the right, for what the agent made or needs from the person.

**I would ship the denser of the two sizes**, and keep A's sizes as a choice called "larger text". A's sizes were drawn for one wide column. With sheets beside it, the talk has 480 px at 1440, and only 6 of 11 entries fit. The denser size shows 9.

![Both sizes](visual-direction/round-2/screenshots/d-mix_sizes_left-a_right-dense.png)

## How the line and the sheets belong together

- Each step that made something has a small sheet sign. Press its words or its point, and its sheet comes to the front.
- The chosen point gets a ring, and a thin grey rule runs from it towards the sheets. The sheet's tab carries the same time as the point.
- It works the other way too: press a sheet and its point is marked and scrolls into view.
- With the keyboard, the words are the button. The focus stays there, so a person can go down the line and look at one sheet after another.
- **A decision exists once.** The conversation has one short line at the yellow point, "Send this message to the shop team?". The buttons are on the sheet only. After the decision the yellow goes out, and the line says what happened.
- **Scrolling:** the line has no gap between two entries. While an answer grows, the newest point and the yellow point stay in view. If the person has scrolled away, the page does not pull them back, and a round button leads to the newest.

## On a phone

The talk is alone on the screen. A line with the sheet sign opens its sheet from below, with the others behind it. "Back to the talk" or Escape closes it, and the focus returns to the line. The same happens in every window under 960 px.

![Phone](visual-direction/round-2/screenshots/d-mix_phone_a-three_dense-three.png)

## What changed, in numbers

Sizes in px on a computer, at the browser's normal text size.

| | A, round 2 | C, round 2 | Mix, as in A | Mix, denser |
|---|---|---|---|---|
| Conversation text | 17 | 17 | 17 | 14.5 |
| The person's words | 28 | 24 | 28 | 18 |
| Title of a sheet, or A's question | 24 | 36 | 24 | 21 |
| Next time ("Monday 08:00") | 56 | 76 | 24 | 21 |
| Sidebar and tool steps | 15 | 15 | 15 | 13 |
| Code | 14 | 15 | 14 | 13 |
| Smallest text | 11 | 11 | 13 | 12 |
| Buttons, high | 44 | 44 | 44 | 34 |
| Row in the list, high | 54 | 54 | 36 | 30 |

What fits on the screen, with the same 22 rows in the list and the same talk. An entry counts only when all of it is visible.

| Window | | C, round 2 | Mix, as in A | Mix, denser |
|---|---|---|---|---|
| 1280 x 720 | list rows | 8 | 11 | 14 |
| | entries | 4 of 9 | 5 of 11 | 6 of 11 |
| | words | 112 | 104 | 129 |
| 1440 x 900 | list rows | 10 | 15 | 20 |
| | entries | 6 of 9 | 6 of 11 | 9 of 11 |
| | words | 148 | 133 | 220 |
| 1920 x 1080 | list rows | 13 | 20 | 22, all |
| | entries | 8 of 9 | 8 of 11 | 11 of 11 |
| | words | 211 | 192 | 249, all |

The mix has 11 entries because each thing with a sheet is its own point. In A's sizes it shows fewer words than C did, since the line and its times take 112 px of width. This is the main reason for the denser size.

![C before, and the denser mix](visual-direction/round-2/screenshots/d-mix_before-c-left_dense-mix-right.png)

- **1280:** the sidebar and the sheets give way first. The talk keeps about 430 px, the sheet about 440 px.
- **1920:** text stops at 688 px in A's sizes and 608 px in the denser one, and the sheets at 640 and 608 px. The rest is black space round the talk.
- [Picture at 1280](visual-direction/round-2/screenshots/d-mix_1280_left-a_right-dense.png), [picture at 1920](visual-direction/round-2/screenshots/d-mix_1920_top-a_bottom-dense.png), [light theme](visual-direction/round-2/screenshots/d-mix_light_left-a_right-dense.png), [the two yellows](visual-direction/round-2/screenshots/d-mix_yellow_clear-left_soft-right.png).

## The newer parts of the page

![Sign-in, schedules, bot, calls](visual-direction/round-2/screenshots/d-mix_signin_schedules_bot_calls.png)

| Part | How it looks in this direction |
|---|---|
| **Sign-in in a chat or task** | The yellow point says "Sign in to Notes". The sheet holds the facts, the exact call that runs afterwards, and the two buttons |
| **Sign-in pop-up** | The same sheet, lifted to the middle over a dark page, for when the person is somewhere else. [Picture](visual-direction/round-2/screenshots/d-mix_signin-popup.png). It must never show at the same time as the sheet, or the decision would exist twice |
| **Bots** | A plain list of connections and members on black, without a line, because it has no times. Each connection opens as a sheet with whose account it uses, its tools and their rules |
| **Record of calls** | The past on the line, the newest last. A filled point was made, a hollow one was not, and the words say so too. The sheet shows what was sent |
| **Schedules** | The future on the line: dotted, with the next one yellow. Each entry says command, watch or agent, and what it costs. The sheet holds the time, the command, the last runs and the buttons. An agent schedule that always does the same offers "Make it a command" |

## Changes to the present page, in order

Files are in `harness/webui/src`. Each step can be shipped by itself, and this list replaces the ones of rounds 1 and 2.

1. **`styles.css`, variables.** Replace both colour blocks and add the sizes below. Nothing else on the page should hold a size of its own.
2. **`styles.css`, plain controls.** Main button white, second button a quiet fill, no outlines on rows, sidebar and ordinary buttons. Yellow leaves `mark`, button hover and every filled area.
3. **`Sidebar.tsx`.** One line for each task: title, then its state or time at the right. A yellow point only under "Needs you".
4. **`Conversation.tsx`: `Stream`, `Entry`, `Activity`, `KeptMarker`.** Draw the line. Each entry gets its time, its point and a brightness from old to new. `KeptMarker` becomes the loop. Scrolling follows the newest point only when the person is at the end.
5. **`ProofPanel.tsx` and `.right`.** The panel becomes the pile of sheets. `ApprovalCard`, `NextWake`, the checks, changed files and test output are sheets. What needs a person comes to the front.
6. **Join both.** Each entry with a sheet gets its id, and one shared state says which sheet is in front. This needs events that name the file, test or call they belong to, so check `events.ts` first.
7. **`Conversation.tsx`: `RunLine` goes.** The line and the sheets now say the same thing.
8. **`Connect.tsx`: `CardBox`, `CardFacts`, `CardActions`, `CardDialog`.** The card in the conversation becomes the short line. Facts and buttons move to the sheet, and the dialog shows the same sheet.
9. **`Composer`.** One filled field with round send and stop buttons. Engine and folder become quiet text.
10. **`Drawer.tsx`.** Under 60em it carries the pile from below, with "Back to the talk", Escape and focus return.
11. **`Bots.tsx`: `ConnectionCard`, `Tools`, `Members`.** The list stays in the middle, and one connection opens as a sheet.
12. **`SignIns.tsx`: `Record`,** and **`Pages.tsx`: `CalendarPage`** or the new schedules page. Both use the same line component, one for the past and one for the future.
13. **Settings:** "larger text" sets `data-size="large"`. The font Hanken Grotesk must be added, or the page keeps Atkinson Hyperlegible Next, which is wider.

```css
:root {
  --bg:#000; --ink:#fff; --body:#dededa; --soft:#959591; --line:#262625; --edge:#6e6e6b; --up:#161615;
  --up2:#242423; --lit:#333331; --s0:#121211; --rim:#2a2a29; --s1:#0e0e0d; --s2:#171716; --s3:#212120;
  --s4:#333331; --gap:#000; --mark:#ffd60a; --live:#ffd60a; --caret:#ffd60a; --ring:0 0 0 0 transparent;
  --pass:#6fd597; --fail:#ff968c; --focus:#fff; --solid:#fff; --solid-ink:#000; --solid-2:#dededa;
  --veil:rgb(0 0 0/.72);
}
:root[data-theme="light"] {
  --bg:#fff; --ink:#000; --body:#2a2a28; --soft:#666663; --line:#e4e4e1; --edge:#868682; --up:#f3f3f1;
  --up2:#e6e6e3; --lit:#d6d6d2; --s0:#fff; --rim:#dcdcd8; --s1:#f7f7f5; --s2:#f0f0ed; --s3:#fff;
  --s4:#ececea; --gap:rgb(0 0 0/.12); --caret:#000; --live:#000; --ring:0 0 0 1px #000; --pass:#0f6b3c;
  --fail:#b3261e; --focus:#000; --solid:#000; --solid-ink:#fff; --solid-2:#333331; --veil:rgb(0 0 0/.4);
}
/* Sizes: the denser step, which I would ship */
:root {
  --t-xs:.75rem; --t-c:.8125rem; --t-s:.8125rem; --t:.90625rem; --field:.90625rem; --t-title:1.3125rem;
  --t-you:1.125rem; --t-start:1.875rem; --t-word:.9375rem; --w-you:500; --lh:1.4375rem; --ly:1.5625rem;
  --eg:1.125rem; --tm:4.125rem; --gt:1.875rem; --lw:2.75rem; --lp:3.75rem; --tp:.5rem; --de:.75rem;
  --g1:.25rem; --g2:.5rem; --g3:.75rem; --g4:1rem; --g5:1.375rem; --r-s:.375rem; --r:.625rem;
  --r-l:.875rem; --ctl:2.125rem; --new:2rem; --row:1.875rem; --tab:2.25rem; --side:16.5rem;
  --desk:clamp(24rem,36vw,38rem); --col:44rem;
}
/* The sizes of A, as the choice "larger text" */
:root[data-size="large"] {
  --t-xs:.8125rem; --t-c:.875rem; --t-s:.9375rem; --t:1.0625rem; --field:1.0625rem; --t-title:1.5rem;
  --t-you:1.75rem; --t-start:3.5rem; --t-word:1.1875rem; --w-you:450; --lh:1.75rem; --ly:2.15rem;
  --eg:1.625rem; --tm:4.75rem; --gt:2.25rem; --lw:3.5rem; --lp:4.75rem; --tp:.625rem; --de:.875rem;
  --g1:.375rem; --g2:.625rem; --g3:.875rem; --g4:1.125rem; --g5:1.5rem; --r-s:.5rem; --r:.75rem;
  --r-l:1.375rem; --ctl:2.75rem; --new:2.25rem; --row:2.25rem; --tab:2.75rem; --side:17.5rem;
  --desk:clamp(26rem,36vw,40rem); --col:50rem;
}
```

On a touch screen `--ctl`, `--row`, `--tab` and `--new` become 2.75rem (44 px). Under 60em, `--field` becomes 1rem or more, so that iOS does not zoom in by itself.

## What was checked in round 3

- 172 page states in Chromium: both sizes, both themes, nine views, 1280, 1440, 1920 and 390 px, the space that is left at 200% zoom, and doubled browser text. No page is wider than its window, no control is lower than 24 px, and no file asks the network for anything.
- The lowest text contrast on a rendered page is 5.04. [`contrast.py`](visual-direction/round-2/contrast.py) now covers the mix too and finds no failure. The colours are those of round 2, and so are the named exceptions.
- The line has no gap between any two entries. The newest point stayed in view in each of 24 looks while an answer grew.
- Yellow is between 0.004% and 0.14% of the desktop screen.
- 59 keyboard stops, all with a visible ring. Point, words and sheet all open the same thing. "Approve exactly this" exists once on the page.
- With reduced motion nothing moves, and an answer appears at once.

## Not verified in round 3

- **Which size the owner means.** "Too much zoom" speaks for the denser one, and "i liked the a scole" may speak for A's. Both are in the file, with one switch.
- No real OLED screen, no real phone, only Chromium on Windows. No screen reader and no real person tested it. That iOS does not zoom in is from the known 16 px rule, not from a test.
- Very long talks, dozens of sheets and wide tables are not drawn. A pile of more than about six sheets needs a limit, such as "12 older".
- With browser text at 200% on a 390 px phone everything can be reached, but little fits. Two blocks there are 2 px wider than their column, inside the page.
- I did not check whether the events of the harness already name the file or test that a sheet needs.

---

# Round 2

The owner looked at round 1 and said: "na man the yeallow look woese the other design is okayish". So direction 2, Lit, is **rejected**, and so is any large yellow area. Direction 1, The line, was acceptable but not exciting.

**My choice in this round: C, The desk.** The owner then chose a mix of A and C, see round 3. C has real depth on true black, it uses the whole width, and it is the one a person would remember.

## Why round 1 was only okayish

1. Everything had nearly the same size and weight. A headline was 20 px next to 16 px text, and most labels were bold.
2. Thin grey outlines were around everything: the sidebar, the open row, the arguments, the composer and each button. Nothing stood in front of anything else.
3. The yellow button was the loudest thing on the page, and next to it "Send" was a second loud button.
4. The page was one flat column. The right side was empty and black had no depth, only absence.
5. The font was made to be easy to tell apart, with crossed zeros in every time. That is useful, but it looks technical and not beautiful.

## What the second search says

**Measured** means that I read the value from the page itself, at 1440 px in dark mode. Pages change.

| Topic | Finding | What I did with it |
|---|---|---|
| Size and weight | **Measured** headlines: [Resend](https://resend.com/) 96 px at weight 400, [Raycast](https://www.raycast.com/core-features/ai) 48 px at 500, [Linear](https://linear.app/) 44 px at 590, [v0](https://v0.app/) 32 px at 600. All four have slightly tightened letters | Large type at weight 350 to 450. Size carries the importance, not boldness |
| How many sizes | A pleasing design [generally uses no more than three sizes](https://www.nngroup.com/articles/principles-visual-design/), and the most important thing is the largest | One large size for a headline, one for reading, one for small print. The waiting time is the only larger one |
| Thin type | Apple says to [avoid light weights](https://developer.apple.com/design/human-interface-guidelines/typography), above all for small text | Nothing below 400, except the large serif in B at 350 |
| Reading | Lines of [45 to 90 characters](https://practicaltypography.com/line-length.html) and [120 to 145% line spacing](https://practicaltypography.com/line-spacing.html). One author on dark pages asks for [1.6 or more](https://dev.to/raxxostudios/the-8-css-properties-that-make-dark-uis-feel-premium-1kh7) | About 60 to 85 characters. I followed the second advice, 1.62 to 1.68, because light text on black looks denser |
| Depth on black | Shadows are hard to see in the dark, so [higher surfaces are lighter, as if lit from the front](https://atlassian.design/foundations/elevation). A [faint gradient on a surface](https://dev.to/raxxostudios/the-8-css-properties-that-make-dark-uis-feel-premium-1kh7) looks like light on its top edge | C has three surface steps, a one pixel lit top edge and a slow fade to darker. No glow |
| Corners | An inner corner should be [no rounder than the outer one](https://vercel.com/design/guidelines). Vercel uses [6, 12 and 16 px by height](https://vercel.com/geist/materials.md) | Sheets 22 px, blocks inside them 14 px, buttons fully round |
| Composer | One essay calls the resting composer [the most seen surface of the product](https://ceiling.vercel.app/library/prompt-surface/composer-at-rest) and asks for one verb and few choices beside it. **Measured:** [v0](https://v0.app/), [Grok](https://grok.com/) and [Perplexity](https://www.perplexity.ai/) all place one short question above one filled field | One question, one field, one round white button. Engine and folder are quiet text |
| Motion | Interface motion should [stay under 300 ms](https://emilkowal.ski/ui/7-practical-animation-tips), start fast and be [interruptible](https://emilkowal.ski/ui/great-animations). What is used hundreds of times a day [should hardly move](https://rauno.me/craft/interaction-design) | 160 to 280 ms, only as an answer to an action. Opening the menu does not move at all |
| Empty page | An empty state should [show the status and a direct way to the main task](https://www.nngroup.com/articles/empty-state-interface-design/) | B lists the work under the question. C lets the two things that need you look out from behind the composer |

**Opinion.** The common thread of these pages is that they take things away: fewer outlines, fewer weights, one bright button. Two sources are essays by single authors and not studies: the dark page article and the composer essay.

## The three versions

| | Idea | Type | Yellow with an approval open |
|---|---|---|---|
| **A, [The line refined](visual-direction/round-2/a-the-line.html)** | One line runs through the work. It starts grey and gets brighter towards now. Dashed yellow leads to the point where it waits, and a rewind is a loop | Hanken Grotesk. Your words 28 px, the next time 56 px | 0.07% |
| **B, [Headline](visual-direction/round-2/b-headline.html)** | No boxes around the talk and no sidebar. What you write becomes the headline, and you write it in the same large serif | Newsreader for you and for headings, 46 px. Instrument Sans for the agent | 0.02% |
| **C, [The desk](visual-direction/round-2/c-the-desk.html)** | You talk on black at the left. Results lie at the right as a pile of sheets, the newest in front and lightest. Press one at the back and it comes forward | Host Grotesk. Your words 24 px, the sheet's heading 36 px, the next time 76 px | 0.08% |

Code is in Geist Mono in all three. The fonts are inside the files, so the versions look the same on every system. [Licences](visual-direction/round-2/FONT-LICENSES.txt).

![A](visual-direction/round-2/screenshots/a-the-line_chat-top_desktop_dark.png)
![B](visual-direction/round-2/screenshots/b-headline_chat-top_desktop_dark.png)
![C](visual-direction/round-2/screenshots/c-the-desk_chat_desktop_dark.png)

### What each does well, and its price

- **A** tells the story of a long task best. Its price: it is still one column, and it is the least new of the three.
- **B** is the most beautiful to read and the calmest. Its price: without a sidebar, other work is one press away, and large type means more scrolling in long chats.
- **C** shows the talk and the result at the same time. An approval has a fixed place and does not scroll away. Its price: the talk column is narrower, and it needs the most building work. On a phone the sheets lie under the talk.

### Why C

1. It answers the clearest faults of round 1: no depth, an empty right side, nothing to remember.
2. The front sheet is always the thing that matters now: the message to approve, the next time or the proof. That fits what the product does.
3. The present page already has a right column with approvals and proof, `ProofPanel`. C gives that column a form.

If the owner loves the type of B, its serif can be used for the headings in C. I have not drawn that mix.

### The two yellows

Clear `#ffd60a` is on the left and soft `#f3d98b` on the right, in both themes. I would keep the clear one. At this small size the soft one reads as beige, and it is closer to white, so it says less.

![A in both yellows](visual-direction/round-2/screenshots/a-the-line_yellow_clear-left_soft-right.png)
![B in both yellows](visual-direction/round-2/screenshots/b-headline_yellow_clear-left_soft-right.png)
![C in both yellows](visual-direction/round-2/screenshots/c-the-desk_yellow_clear-left_soft-right.png)

## Colours and contrast

The three versions share one set of colours. Ratios are against the page and come from [`round-2/contrast.py`](visual-direction/round-2/contrast.py), which found no failure.

| Token | Dark | Ratio | Light | Ratio |
|---|---|---|---|---|
| `--bg` | `#000` | | `#fff` | |
| `--ink`, headings; `--solid`, main button; `--focus` | `#fff` | 21.00 | `#000` | 21.00 |
| `--body`, reading text | `#dededa` | 15.57 | `#2a2a28` | 14.38 |
| `--soft`, small print | `#959591` | 6.99 | `#666663` | 5.76 |
| `--edge`, composer outline | `#6e6e6b` | 4.11 | `#868682` | 3.65 |
| `--up`, quiet surface and second button | `#161615` | 1.16 | `#f3f3f1` | 1.11 |
| `--line`, dividers | `#262625` | 1.39 | `#e4e4e1` | 1.27 |
| `--mark`, clear | `#ffd60a` | 14.88 | `#ffd60a` | 1.41 |
| `--mark`, soft | `#f3d98b` | 15.11 | `#f3d98b` | 1.39 |
| `--pass` | `#6fd597` | 11.64 | `#0f6b3c` | 6.59 |
| `--fail` | `#ff968c` | 9.99 | `#b3261e` | 6.54 |

Only in C: the sheets are `#0e0e0d`, `#171716` and `#212120` in dark, and `#f7f7f5`, `#f0f0ed` and `#fff` in light. The lowest text contrast on the front sheet is 5.36 in dark, and on any sheet 5.04 in light.

**Exceptions, all on purpose**

- The fill of the second button, such as "Deny", is below 3:1. Its word carries it, at 12.66 or more.
- In the light theme, yellow alone is 1.41 or less. Each yellow sign there has a thin black edge at 14.88 or more, and the words beside it say the same thing.
- Dividers and the steps between the sheets are below 3:1. They are decoration, and every sheet has its name in text.

## What was checked in round 2

- 75 page states in Chromium, as in round 1. Nothing is wider than 390 px, and the chat page also fits at 320 px. The lowest text contrast on a rendered page was 5.04.
- Yellow on the desktop screen is between 0.01% and 0.09% in the four states that I measured.
- Every keyboard stop in the chat page has a visible ring. In B the composer shows focus by a thicker, brighter line.
- Escape closes the pop-up and the phone menu. Approving puts out the yellow and says what was sent. A message that you send moves from the composer to its place.
- With reduced motion nothing moves. No file asks the network for anything.
- I looked at the final states and compared the approval, proof and empty pages with round 1.

## Not verified in round 2

- No real OLED screen. C has dark grey sheets, which matter for smearing. On a computer they stay still, but on a phone they scroll with the page, so C needs that look most.
- Only Chromium on Windows. No screen reader and no real person tested it.
- The mock-ups have one short conversation. Very long answers, many sheets and wide tables are not drawn.
- ChatGPT showed only a robot check and x.ai refused to open, so neither is used here.

---

# Round 1

Kept as a record. The recommendation, the change list and the advice to reuse the yellow block of Lit are replaced by rounds 2 and 3.

**Recommendation in round 1: direction 1, The line.** It puts the product's own idea on the page: work runs along a line, comes back at a time, and ends in proof. It stays calm for a page that is open all day, and it can be built from the components that exist.

| | Open this | Idea | Yellow on the first screen, approval open / waiting / empty |
|---|---|---|---|
| 1 | [The line](visual-direction/1-the-line.html) | One line runs through the work. White is what happened, yellow is what is live or next. | 0.6% / 0.5% / under 0.1% |
| 2 | [Lit](visual-direction/2-lit.html), **rejected by the owner** | The page is black and white until it needs a person. Then a whole band turns yellow. | 23.2% / 5.8% / 3.5% |
| 3 | [Tickets](visual-direction/3-tickets.html) | Talk is white on black. Anything with a consequence is a white ticket whose stub shows its state. | 3.6% / 4.3% / 0.1% |

Add `#chat`, `#signin`, `#waiting`, `#done` or `#empty` to the address for each state, and `?theme=light` before the `#` for the light theme. The [screenshots](visual-direction/screenshots/) show every state at 1440x900 and 390x844.

| 1, The line | 2, Lit | 3, Tickets |
|---|---|---|
| ![The line, chat](visual-direction/screenshots/1-the-line_chat_desktop_dark.png) | ![Lit, chat](visual-direction/screenshots/2-lit_chat_desktop_dark.png) | ![Tickets, chat](visual-direction/screenshots/3-tickets_chat_desktop_dark.png) |
| ![The line, waiting](visual-direction/screenshots/1-the-line_waiting_desktop_dark.png) | ![Lit, waiting](visual-direction/screenshots/2-lit_waiting_desktop_dark.png) | ![Tickets, waiting](visual-direction/screenshots/3-tickets_waiting_desktop_dark.png) |
| ![The line, phone](visual-direction/screenshots/1-the-line_chat_phone_dark.png) | ![Lit, phone](visual-direction/screenshots/2-lit_chat_phone_dark.png) | ![Tickets, phone](visual-direction/screenshots/3-tickets_chat_phone_dark.png) |

## What the research says

Linked statements come from a page I opened. **Opinion** marks my own judgement. **Measured** marks something I measured myself.

### Black with one strong accent

**Measured.** I opened public home pages at 1440x900 in dark mode and counted pixels by colour on the first screen. The counts depend on where I drew the line between colours, and pages change.

| Page | Yellow | Black | White | Note |
|---|---|---|---|---|
| [ClickHouse](https://clickhouse.com/) | 1.5% | 69% | 1% | yellow on two buttons and two words |
| [Binance](https://www.binance.com/en) | 1.6% | 1% | 1% | 94% dark grey, `rgb(24, 26, 32)` |
| [Caterpillar](https://www.cat.com/en_US.html) | 0.5% | 1% | 73% | a light page can still belong to yellow |
| [Vercel Geist, colours](https://vercel.com/geist/colors) | 0.6% | 83% | 1% | true `rgb(0, 0, 0)`; its yellow is only a colour sample |
| [Raycast](https://www.raycast.com/) | 0% | 94% | 1% | |

- A third-party description of the ClickHouse look names [one yellow, no second brand colour and no drop shadows](https://www.shadcn.io/design/clickhouse). It is not ClickHouse's own document.
- A third-party description of a one-yellow poster site gives the rule that [a second accent breaks the highlighter logic](https://styles.refero.design/style/657e55de-8cff-4d24-9a4e-17d3b7593a55).
- Vercel's system gives each grey one job: [steps 4 to 6 are borders, 9 and 10 are text](https://vercel.com/geist/colors.md). It says to use the second background sparingly.
- Linear made its sidebar dimmer so that the work takes precedence. Its two rules: [do not compete for attention you have not earned, and structure should be felt, not seen](https://linear.app/now/behind-the-latest-design-refresh).
- **Opinion.** Yellow looks expensive on black because there is little of it. It should be a signal and not a brand coat. Send stays white, so yellow is left for "this needs you" and "this continues".

### OLED black

- Smearing is real but I found no measurement for phones. A designer reports that pixels which must switch on [cannot keep pace with scrolling and leave a smear](https://www.macstories.net/linked/designing-a-dark-theme-for-oled-iphones/); in the example described there, a dark grey square lags behind a light grey one. That app chose a very dark grey instead of black.
- **Opinion, drawn from that example:** dark grey is what lags, so the parts that scroll should have few dark grey areas. All three directions use black, bright text and thin outlines there. This needs a look on a real OLED phone.
- Halation: for some people, such as those with astigmatism, light text on dark [can blur or show halos](https://www.smashingmagazine.com/2025/04/inclusive-dark-mode-designing-accessible-dark-themes/). The same article advises dark grey instead of pure black.
- A review of studies found that people with normal vision [mostly read better in light mode](https://www.nngroup.com/articles/dark-mode/), while some people with cloudy eyes do better in dark mode. So the light theme must be a full equal and the choice must stay easy to reach.
- Platforms do not agree on black. Google's Material lesson starts from [`#121212`, and shows height with lighter surfaces because shadows do not show](https://codelabs.developers.google.com/codelabs/design-material-darktheme). Google's watch guidance says [build from black](https://developer.android.com/design/ui/wear/guides/styles/color). Apple uses [a dimmer base and a brighter raised colour](https://developer.apple.com/design/human-interface-guidelines/dark-mode), and asks for 4.5:1 at least and 7:1 where possible.
- **Opinion.** The owner asked for true black, and that is a fair choice against the usual advice. Two things soften it: body text in directions 1 and 3 is slightly off white, and body weight stays regular.

### Contrast rules for yellow

- Text needs [4.5:1, or 3:1 when large, and the numbers may not be rounded up](https://www.w3.org/WAI/WCAG22/Understanding/contrast-minimum.html).
- Controls, states and focus marks need [3:1 against what is next to them](https://www.w3.org/WAI/WCAG22/Understanding/non-text-contrast.html). That page shows yellow on white as a failure, both for a filled star and for a focus ring.
- The stricter focus rule (level AAA) asks for [an area as large as a 2 pixel outline and a 3:1 change](https://www.w3.org/WAI/WCAG22/Understanding/focus-appearance.html).
- Colour may not be [the only sign of a meaning](https://www.w3.org/WAI/WCAG22/Understanding/use-of-color.html).
- **How the light theme keeps the identity.** Yellow is never text or a thin line on white. It is a filled area with black text, and a black edge wherever its shape matters. Black takes over the strong role that white has in the dark theme.
- The focus ring is white on black and black on white, with a gap. It is never yellow, so focus cannot be mistaken for "needs you".

### How chat and agent pages handle it

| Part | What I found | What the mock-ups do |
|---|---|---|
| Conversation | Elastic puts [your message in a shape on the right and the agent's answer plainly on the page](https://discuss.elastic.co/t/dec-17th-2026-en-chat-ux-the-design-side-of-elastic-conversational-experience/392393.md), and keeps text narrower than the area | Answers never sit in a box. Your words are bold in 1 and 2, outlined on the right in 3 |
| Tool steps | Claude Code's desktop app [folds tool calls into summaries by default](https://code.claude.com/docs/en/desktop.md), with a view that shows all | One plain sentence such as "Read 2 files, searched once, ran the tests", which opens |
| Streaming | One practitioner advises [reserving space so the page does not jump](https://dev.to/khiem_nguyen_cb052493dab2/8-agent-ui-patterns-52d) | The mock-ups lay out all words first, so the height stays the same. A real stream has unknown length, so there only finished lines can stay still |
| Approval | The same article: [show exact arguments, not a summary, with two buttons](https://dev.to/khiem_nguyen_cb052493dab2/8-agent-ui-patterns-52d). MUI's chat [pauses the stream until the person answers](https://mui.com/x/react-chat/ai-and-agents/tool-approval/) | Exact arguments, whose account, how long it stays open, "Approve exactly this" and "Deny" |
| Composer | Claude Code lets you [send a correction without stopping the work](https://code.claude.com/docs/en/desktop.md). Elastic warns against [a cockpit of buttons](https://discuss.elastic.co/t/dec-17th-2026-en-chat-ux-the-design-side-of-elastic-conversational-experience/392393.md). ChatGPT [moved its tools into one menu](https://www.bgr.com/tech/chatgpt-got-a-makeover-but-all-of-your-ai-tools-are-still-there/) in 2025 | One box with text and actions together. Stop and Send are both there during work |
| Scrolling | A common component [follows the newest text and offers a button when you have scrolled up](https://elements.ai-sdk.dev/components/conversation) | Not in the mock-ups. It is in the change list |
| Sidebar, history | Claude Code can [group, sort and filter sessions](https://code.claude.com/docs/en/desktop.md) | Grouped by what they need from you: Needs you, Working, Waiting, Done, Chats |
| Empty state, phone | I found no strong source | **Opinion.** The composer moves up under one question. On a phone the count "2 need you" stays in the top bar |

## The three directions

Every ratio below is printed by [`contrast.py`](visual-direction/contrast.py), which reads the colours out of the mock-ups. The font is Atkinson Hyperlegible Next, which the page already uses ([licence](visual-direction/FONT-LICENSE.txt)). In all three, green and red appear only on checks and proof, and never on code changes.

### 1. The line

**Idea.** One line runs through the work: white for what happened, yellow for what is live or next, a green square for proof.

| Token | Dark | Ratio on page | Light | Ratio on page |
|---|---|---|---|---|
| `--bg` | `#000000` | | `#ffffff` | |
| `--ink` | `#f1f1ee` | 18.56 | `#0a0a0a` | 19.80 |
| `--soft` (now `--muted`) | `#a3a3a0` | 8.30 | `#5a5a57` | 6.92 |
| `--edge`, control outlines | `#737370` | 4.42 | `#7b7b77` | 4.25 |
| `--line`, dividers only | `#2b2b2a` | 1.48 | `#dededa` | 1.35 |
| `--mark`, with `#000000` text on it at 14.88 | `#ffd60a` | 14.88 | `#ffd60a` | 1.41 |
| `--mark-edge`, `--live` | `#ffd60a` | 14.88 | `#0a0a0a` | 19.80 |
| `--pass` | `#5fd38d` | 11.19 | `#0f6b3c` | 6.59 |
| `--fail` | `#ff8f85` | 9.52 | `#b3261e` | 6.54 |
| `--focus`, `--solid` | `#ffffff` | 21.00 | `#0a0a0a` | 19.80 |

- **Type:** one family. Your words 20 px bold, answers 16 px, times 28 px in a yellow label.
- **Shape:** no cards in the conversation. Outlines only around the arguments and the composer. Corners 6 to 12 px.
- **Motion:** the live point beats slowly and the text cursor blinks. Nothing else moves by itself.
- **The chat page:** times stand left of the line, and disappear on a phone. A rewind is a loop in the line. An open approval is a hollow yellow point where the line stops. Proof is the end of the same line, so most of the right column is no longer needed.
- **Weak point:** the quietest of the three. A person who wants a loud page will miss that.

### 2. Lit (rejected by the owner)

**Idea.** Black and white until it needs you, then a full-width yellow band. The amount of yellow is the amount of attention that is owed.

| Token | Dark | Ratio on page | Light | Ratio on page |
|---|---|---|---|---|
| `--bg` | `#000000` | | `#ffffff` | |
| `--ink`, `--focus`, `--solid` | `#ffffff` | 21.00 | `#000000` | 21.00 |
| `--soft` | `#a8a8a8` | 8.83 | `#595959` | 7.00 |
| `--edge` | `#787878` | 4.76 | `#767676` | 4.54 |
| `--line`, dividers only | `#303030` | 1.59 | `#d9d9d9` | 1.41 |
| `--mark`, with `#000000` text on it at 16.57 | `#ffe600` | 16.57 | `#ffe600` | 1.27 |
| `--mark-edge` | `#ffe600` | 16.57 | `#000000` | 21.00 |
| `--pass` | `#4fd98a` | 11.62 | `#0b6b39` | 6.61 |
| `--fail` | `#ff8a80` | 9.20 | `#b3261e` | 6.54 |

- **Type:** headings in a road-sign face from the system (Bahnschrift on Windows, DIN Alternate on Apple, else the page font). "Monday 08:00" is up to 132 px high.
- **Shape:** square, edge to edge, no cards.
- **Motion:** the band opens once from its top edge in 0.22 s.
- **The chat page:** approvals cross the whole page, and the sign-in pop-up is solid yellow.
- **Weak point:** the most memorable and the most tiring. With approvals several times a day, it shouts. The heading face also differs between computers unless a font is added.

### 3. Tickets

**Idea.** White tickets on a black board. The torn-off stub is yellow while it needs you or continues, and turns white with green words when the work is proven.

| Token | Dark | Ratio on page | Light | Ratio on page |
|---|---|---|---|---|
| `--bg` | `#000000` | | `#f1f1ef` | |
| `--ink` | `#f4f4f2` | 19.07 | `#0b0b0b` | 17.40 |
| `--soft` | `#a6a6a3` | 8.60 | `#575755` | 6.40 |
| `--edge` | `#757572` | 4.54 | `#757572` | 4.09 |
| `--line`, dividers only | `#2c2c2b` | 1.50 | `#d2d2ce` | 1.34 |
| `--mark`, with `#000000` text on it at 14.18 | `#ffcf0d` | 14.18 | `#ffcf0d` | 1.31 |
| `--pass` | `#62d391` | 11.25 | `#0f6b3c` | 5.82 |
| `--fail` | `#ff9187` | 9.65 | `#b3261e` | 5.78 |
| `--focus` | `#ffffff` | 21.00 | `#0b0b0b` | 17.40 |
| `--sheet`, the ticket | `#ffffff` | 21.00 | `#0b0b0b` | 17.40 |
| `--sheet-ink`, on the ticket | `#0b0b0b` | 19.68 | `#ffffff` | 19.68 |
| `--sheet-soft`, on the ticket | `#595957` | 7.02 | `#b4b4b1` | 9.47 |
| `--sheet-edge`, on the ticket | `#757572` | 4.62 | `#8a8a87` | 5.69 |
| `--sheet-pass`, on the ticket | `#0f6b3c` | 6.59 | `#62d391` | 10.54 |

- **Type:** the agent speaks in a reading serif from the system (Charter, Sitka or Georgia). The interface and the person use the page font.
- **Shape:** the ticket with a tear line and punched holes is the only strong shape.
- **Motion:** the stub slides into place once in 0.26 s.
- **The chat page:** approval, sign-in, waiting and proof share one shape, so people learn it once.
- **Weak point:** large white areas on black are bright at night, and every surface needs a second set of colours. The serif differs between computers.

### Named exceptions to the contrast limits

- `--line` is below 3:1 everywhere. It only divides, and nothing is lost without it.
- Yellow against a light page is 1.27 to 1.41. It never stands alone there: a black edge, black text or a black ticket marks the part. In direction 2, the light "Monday 08:00" has no black edge, because its black text carries the meaning.
- In direction 3, the yellow stub against the white ticket is 1.48. The dashed black tear line separates them.

### What was checked

- 75 page states in Chromium: 3 directions, 5 states, 2 sizes and 2 themes, plus top of chat, focus and phone menu.
- Nothing is wider than the page at 390 px. The chat page also fits at 320 px. The lowest text contrast on any rendered page was 5.78.
- With the keyboard, every stop in the chat page had a visible ring. Escape closes the pop-up and the phone menu, and focus goes back.
- With reduced motion, nothing moves. No mock-up asks the network for anything.

## Why The line

1. **It says what the product does.** Other chat pages show messages. This one shows runs, a next time and proof as one thing. The page already has a small run line in the header; this makes it the spine.
2. **It gives yellow one meaning and enough room to be seen.** On an idle page there is almost none, so one yellow point is found at once.
3. **It lasts.** The page is meant to be open all day. Lit is stronger in a picture and harder to live with.
4. **It is the smallest change.** Directions 2 and 3 need new surfaces, and 3 needs a second colour set.

Replaced by round 2, since the owner rejected large yellow areas: if the owner wants more force, take one thing from Lit: the solid yellow "2 need you" block at the top of the sidebar. It works with The line and appears only when something is owed.

## Changes to the present page, by effect

Files are in `harness/webui/src`. The names on the left exist today unless marked new.

1. **Colours, `styles.css` `:root` and `[data-theme="dark"]`.** Set the values from direction 1. `--bg`, `--panel` and `--side` all become the page colour. `--muted` takes the `--soft` value. Add `--mark-edge` and `--live` (new). This alone gives most of the look. Today's dark page is blue-grey, and `--panel` against `--bg` is only 1.12:1.
2. **The line, `Stream` and `Entry` in `Conversation.tsx`, with `.message`, `.activity` and `.cut`.** Give every entry a time, a point and a body. `StoredEvent.at` holds the time, but `Item` in `events.ts` does not carry it yet, so add it there.
3. **Next run and proof at the end of the line, `RunLine`, `.runline`, `.gate-mark` and `ProofPanel.tsx`.** Show `NextRun` content and the checks as the last entry. Keep limits, runs and cost behind the "Proof and limits" button. The header then holds only the title and one line.
4. **Approvals and sign-ins, `ApprovalCard` in `ProofPanel.tsx`, the cards in `Connect.tsx`, `.approval.open` and `.modal`.** Yellow with black text for the one button that lets work go on, outlines for the others. Add a yellow top edge to `.modal`. Move focus to its heading when it opens.
5. **One composer box, `Composer` and `.composer`.** Outline the whole box and put engine, folder, "Make it a task" and Send inside. Shorten `RunsAsYou` to one line under the box, with the full text behind it. Keep its warning about `worker approve` complete.
6. **Empty state, `.start`.** Put the composer directly under "What should get done?" and make the heading 40 px.
7. **Sidebar, `Sidebar.tsx`, `.row` and `[data-group] .time`.** A small point shows the state: filled yellow for needs you, yellow ring for waiting, white for working, green square for proven. Remove the yellow behind each time. Make "New chat" an outline button.
8. **Tool steps, `Activity`.** Write the summary as a sentence instead of a list of tool names, and line up verb, target and result. Show a failed call in white with the word "failed", since red belongs to proof. Today `.error` is red for every error, so this needs the owner's yes.
9. **Focus and hover, `:focus-visible` and `button:hover`.** White ring in dark, black in light, 2 px with a 3 px gap. Remove the yellow frame on hover, because yellow would then mean two things.
10. **Rewind, `KeptMarker` and `.cut`.** Replace the dashed box by the loop in the line and the sentence "Rewound: kept 2 findings, took out about 38,000 tokens".
11. **Streaming, `useFollow` and the streaming entry.** Yellow text cursor, a beating point, and a "Newest" button when the reader has scrolled up.

## Not verified

- No real OLED screen was used. Smearing and halos should be checked on a phone before the colours are fixed.
- I found no measurement of black smearing on phones, only reports.
- I looked in Chromium on Windows only. Directions 2 and 3 will look different on Apple and Linux because of their system fonts. Direction 1 brings its main font, but code uses a system font.
- No screen reader and no real person tested the mock-ups.
- Some pages refused to open, among them Material's own dark theme page (empty without scripts), a Medium article and Blur Busters. They are not cited.
