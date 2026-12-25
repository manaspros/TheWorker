# A visual direction for the chat page

25 December 2026. Three directions in true black, yellow and white, each as a working mock-up. All content in the mock-ups is invented.

**Recommendation: direction 1, The line.** It puts the product's own idea on the page: work runs along a line, comes back at a time, and ends in proof. It stays calm for a page that is open all day, and it can be built from the components that exist.

| | Open this | Idea | Yellow on the first screen, approval open / waiting / empty |
|---|---|---|---|
| 1 | [The line](visual-direction/1-the-line.html) | One line runs through the work. White is what happened, yellow is what is live or next. | 0.6% / 0.5% / under 0.1% |
| 2 | [Lit](visual-direction/2-lit.html) | The page is black and white until it needs a person. Then a whole band turns yellow. | 23.2% / 5.8% / 3.5% |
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

### 2. Lit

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

If the owner wants more force, take one thing from Lit: the solid yellow "2 need you" block at the top of the sidebar. It works with The line and appears only when something is owed.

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
