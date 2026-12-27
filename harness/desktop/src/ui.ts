/** The app's own screen. A plain script without imports, so that the browser takes it as it is. */
declare const app: import("./view").Bridge;

{
  type View = import("./view").View;
  type Agent = import("./view").AgentView;
  type Task = import("./view").TaskView;
  type Example = import("./view").ExampleView;

  const $ = <T extends HTMLElement = HTMLElement>(id: string) => document.getElementById(id) as T;
  const task = $<HTMLTextAreaElement>("task");
  const NAMES = { claude: "Claude", codex: "ChatGPT" } as const;
  const PROGRAMS = { claude: "Claude Code from Anthropic", codex: "Codex from OpenAI" } as const;
  type Who = keyof typeof NAMES;

  /** Tag, class and text or children. Text is never read as HTML. */
  function make<K extends keyof HTMLElementTagNameMap>(tag: K, cls: string, ...inside: (Node | string)[]) {
    const made = document.createElement(tag);
    if (cls) made.className = cls;
    made.append(...inside);
    return made;
  }
  function button(cls: string, id: string, words: string, work: () => unknown) {
    const made = make("button", cls, words);
    made.type = "button";
    made.id = id;
    made.onclick = () => void work();
    return made;
  }
  const quiet = (words: string) => make("p", "q", words);
  const act = (...inside: Node[]) => make("div", "act", ...inside);

  /** Draws a part again only when its content changed, and puts the focus back on the same button. */
  const last = new Map<string, string>();
  function part(id: string, content: unknown, draw: () => Node[]): boolean {
    const key = JSON.stringify(content);
    if (last.get(id) === key) return false;
    last.set(id, key);
    const focused = document.activeElement?.id;
    const inside = $(id).contains(document.activeElement);
    $(id).replaceChildren(...draw());
    if (inside && focused) (document.getElementById(focused) ?? $("promise")).focus({ preventScroll: true });
    return true;
  }
  const text = (id: string, words: string) => {
    if ($(id).textContent !== words) $(id).textContent = words;
  };

  // --- One point on the line -----------------------------------------------------------------------

  const clock = (iso: string | null) => (iso ? new Date(iso).toLocaleTimeString([], { hour: "2-digit", minute: "2-digit", hour12: false }) : "");
  const point = (cls: string, time: string | null, ...inside: (Node | string)[]) =>
    make("article", `e ${cls}`, ...(time ? [make("time", "", clock(time))] : []), make("i", "dot"), make("div", "b", ...inside));

  let v: View;
  let pick: Who | null = null; // whose account, when neither is ready
  let sheet: "list" | "proof" = "proof";
  const ready = (who: Who) => v.agents?.some((a) => a.id === who && a.state === "ready");
  /** Until it is known, it counts as ready: most of the time it is. */
  const who = (): Who => (ready("claude") ? "claude" : ready("codex") ? "codex" : (pick ?? "claude"));
  const named = (words: string) => words.replaceAll("{who}", NAMES[who()]);
  const nobody = () => !!v.agents && !v.agents.some((a) => a.state === "ready");
  const example = (id: string | null): Example | undefined => v.examples.find((e) => e.id === id);

  function found(): Node[] {
    const parts = v.folder.split(/[\\/]/).filter(Boolean);
    const folder = make("span", "", parts.slice(-2).join(" › "));
    folder.title = v.folder;
    const change = v.task ? [] : [button("link", "choose", "Change", () => app.chooseFolder())];
    return [
      ...(v.agents ? [point("mini", null, make("p", "", `${NAMES[who()]} is ready`))] : []),
      point("mini", null, make("p", "", "New files go into ", folder, ...change)),
    ];
  }

  /** Whose account does the work. The maker's own program does it, and the sign-in happens there. */
  function account(): Node {
    const at = (id: Who) => v.agents?.find((a) => a.id === id);
    const near = v.agents?.filter((a) => a.state === "signed_out") ?? [];
    const now = pick ?? (near.length === 1 ? (near[0]?.id ?? null) : null);
    if (!now) {
      const choose = (cls: string, id: string, words: string, to: Who) => button(cls, id, words, () => ((pick = to), draw(), $("agent-go").focus()));
      return point("end acct", null,
        make("h2", "", "Which one do you use?"),
        quiet("The app works with your own Claude or ChatGPT account. One is enough."),
        act(choose("btn", "pick-claude", "Claude", "claude"), choose("btn", "pick-codex", "ChatGPT", "codex"), choose("link", "pick-new", "Neither yet", "claude")),
        quiet(`The work runs in the maker’s own program on this computer: ${PROGRAMS.claude}, or ${PROGRAMS.codex}. You sign in there.`));
    }
    const a = at(now) as Agent;
    const signIn = a.state === "signed_out";
    const other = button("link", "agent-other", "Use the other one", () => ((pick = now === "claude" ? "codex" : "claude"), draw(), $("agent-go").focus()));
    const go = signIn
      ? button("btn", "agent-go", "Sign in", () => app.signIn(now))
      : button("btn", "agent-go", `Open the page of ${a.maker}`, () => app.install(now));
    return point("end acct", null,
      make("h2", "", signIn ? `Sign in to ${NAMES[now]} once` : `Get ${NAMES[now]} for this computer`),
      quiet(signIn ? "Its own sign-in opens. This app never sees your password." : `${a.state === "broken" ? "It is here, but it does not start. " : ""}Its own page opens. Come back when it is there, this page notices by itself.`),
      a.waiting ? make("p", "busy", signIn ? "Waiting for your sign-in" : "Waiting until it is there") : act(go, other),
      quiet(`The work runs in ${PROGRAMS[now]}, a program of its own on this computer. You sign in there, and this app never reads that.`));
  }

  // --- The first task ------------------------------------------------------------------------------

  const PROMISE = "Hand over some work.\nGet it back done, and checked.";

  function first(): void {
    const none = nobody();
    text("promise", PROMISE);
    text("hint", none ? "One question first. You can write your task already." : `Press ${matchMedia("(pointer: coarse)").matches ? "Start" : "Enter"} to try this one, or write your own.`);
    const getting = v.phase === "failed" ? "Something did not start. It is tried again when you press Start."
      : v.phase === "slow" ? "Still getting ready. The first time after an install or an update is the slowest, and you can write already."
      : v.phase === "starting" ? "Getting ready. The first time takes some seconds, and you can write already." : "";
    const status = make("p", "", getting);
    status.setAttribute("role", "status");
    part("talk", ["first", v.agents, v.folder, getting, pick], () => (none ? [account()] : getting ? [point("mini to", null, status)] : found()));
    $("ask").classList.toggle("later", none);
    const now = example(v.draft.example);
    part("examples", [v.examples, chosen], () =>
      v.examples.map((e) => {
        const made = button("", `eg-${e.id}`, e.chip, () => {
          task.value = e.text;
          changed(e.id);
          task.focus();
          task.select();
        });
        made.setAttribute("aria-pressed", String(e.id === chosen));
        return made;
      }),
    );
    text("sees", named(example(chosen)?.sees ?? "{who} gets this sentence. It works in the folder for new files, and asks before it changes files elsewhere."));
    text("problem", v.problem ?? "");
    if (!task.value && before?.screen !== "first") {
      task.value = v.draft.text;
      if (now) task.select();
    }
  }

  let chosen: Example["id"] | null = null;
  function changed(to: Example["id"] | null): void {
    chosen = to;
    void app.draft(task.value, to);
    draw();
  }

  const HEAD: Record<Task["stage"], (t: Task) => [string, string]> = {
    soon: () => ["Working on it.\nYou get it back checked.", ""],
    running: (t) => [t.example ? "Working on it.\nYou get it back checked." : "Working on it.\nYou can leave this page.", "You can write more below."],
    need: () => [PROMISE, "One question first. Then your task starts by itself."],
    checked: (t) => [`Done, and checked.\n${t.proof?.ok ? t.proof.proof : "The check passed"}.`, `${took(t)}How it was checked is at the end.`],
    unchecked: (t) => (t.confirm ? ["Done.\nIs it right?", `${took(t)}Not checked: only you can say that.`] : ["There is an answer.\nIt is not checked.", `The app could not confirm it.${t.until ? ` ${NAMES[who()]} tries once more at ${clock(t.until)}.` : ""}`]),
    asks: () => ["It has a question.\nYour task is safe.", ""],
    off: () => ["All work is stopped.\nYour task is safe.", "Nothing runs until you start it again."],
    unstarted: () => ["Something did not start.\nYour task is safe.", "Nothing was changed."],
    signin: () => [`${NAMES[who()]} wants you to sign in again.\nYour task is safe.`, "This happens now and then."],
    limit: (t) => [`${NAMES[who()]} has a break ${t.until ? `until ${clock(t.until)}` : "for now"}.\nYour task is safe.`, "You have used up what your plan gives you for now."],
    away: () => [`${NAMES[who()]} does not answer.\nYour task is safe.`, "The app tries again by itself."],
    stopped: () => ["It was stopped.\nNothing more happens.", ""],
  };
  const took = (t: Task) => {
    const s = t.endedAt ? Math.round((Date.parse(t.endedAt) - Date.parse(t.sentAt)) / 1000) : 0;
    return s <= 0 ? "" : s < 90 ? `It took ${s} seconds. ` : `It took ${Math.round(s / 60)} minutes. `;
  };

  function opener(to: "list" | "proof", words: string): Node {
    const made = button("ref", `open-${to}`, words, () => ((sheet = to), draw()));
    made.setAttribute("aria-expanded", String(sheet === to));
    return made;
  }

  function result(t: Task): Node[] {
    const p = t.proof;
    if (!p?.ok) {
      const why = t.confirm ? "Not checked. Only you can say whether it is right." : `Not checked. ${p ? p.why : "The app has no proof of it."}`;
      const mine = t.confirm ? [act(button("btn", "right", "Yes, it is right", () => app.act("confirm")), button("btn alt", "open", "No, go on with it", () => app.go("page")))] : [];
      return [...(t.answer ? [point("say", t.endedAt, make("p", "", t.answer))] : []), point("gate open", null, make("p", "ref-less", why), ...mine)];
    }
    const long = t.example === "starts";
    const rows = make("ul", long ? "sum long" : "sum", ...p.rows.map(([a, b]) => make("li", "", make("b", "", a), make("span", "", b))));
    return [
      point("say", t.endedAt, make("p", "", p.intro), rows, ...(p.after ? [make("p", "", p.after)] : []), ...(p.outro ? [make("p", "", p.outro)] : [])),
      point("gate", t.endedAt, opener("proof", `Checked: ${p.proof[0]?.toLowerCase()}${p.proof.slice(1)}`)),
    ];
  }

  function offers(t: Task): Node[] {
    const e = example(t.example);
    const said: Node[] = [];
    if (t.daily !== undefined && e)
      said.push(point("mini", null, make("p", "", t.daily ? `It does this ${e.when} at ${t.daily}` : "Just this once. Schedules are there when you want one.")));
    if (t.keep !== undefined)
      said.push(point("mini", null, make("p", "", `${t.keep ? "It keeps working when you close this window" : `It works only while this window is open${t.daily ? `, also at ${t.daily}` : ""}`}. You can change this in Settings.`)));
    if (t.offer === "daily" && e) {
      const at = make("input", "");
      at.type = "time";
      at.id = "at";
      at.value = "18:00";
      at.required = true;
      return [...said, point("end", null, make("h2", "", e.ask), quiet(named(e.why)),
        act(make("label", "at", "At ", at), button("btn", "yes", e.yes, () => app.answer("daily", true, at.value)), button("btn alt", "no", "No, thanks", () => app.answer("daily", false, ""))))];
    }
    if (t.offer === "keep")
      return [...said, point("end", null, make("h2", "", "Keep working when I close the window, and after I sign in to this computer?"),
        quiet(`${t.daily ? `Then ${t.daily} also works while this window is closed.` : "Then work goes on while this window is closed."} The computer has to be on and awake.`),
        act(button("btn", "yes", "Yes, keep working", () => app.answer("keep", true, "")), button("btn alt", "no", "No, only while it is open", () => app.answer("keep", false, ""))))];
    return said;
  }

  function talk(t: Task): Node[] {
    const you = point("you", t.sentAt, make("p", "", t.text));
    const list = t.list[0] ? [point("tools", t.sentAt, opener("list", `The app listed: ${t.list[0].split(/: |\. /)[0]}`))] : [];
    const live = (words: string, ...more: Node[]) => {
      const p = make("p", "", words, make("span", "caret"));
      p.setAttribute("role", "status");
      return point("say live", null, p, ...more);
    };
    const end = (title: string, why: string, ...more: Node[]) => point("end", null, make("h2", "", title), quiet(why), ...more);
    const page = button("btn", "open", "Open it", () => app.go("page"));
    const agent = v.agents?.find((a) => a.id === who());
    switch (t.stage) {
      case "need": return [you, account()];
      case "soon": return [point("mini to", null, make("p", "", "Getting ready")), you, live("Your task starts by itself in a few seconds.")];
      case "running": return [...found(), you, ...list, live(`${NAMES[who()]} is working on it.`, button("link", "stop-task", "Stop", () => app.act("cancel")))];
      case "checked":
      case "unchecked": return [...found(), you, ...list, ...result(t), ...offers(t)];
      case "unstarted": {
        const more = make("details", "q", make("summary", "", "It did not help"), make("p", "", "Restart the computer. The page then goes on where you are now. This is what it said:"), make("pre", "", v.details));
        return [you, end("Try it once more", "Most of the time the second try works.", act(button("btn", "retry", "Try again", () => app.act("start"))), more)];
      }
      case "off": return [you, end("Start it again?", "You stopped everything. Your task goes on when you start it again.", act(button("btn", "start-task", "Start", () => app.act("start"))))];
      case "signin": return [you, end(`Sign in to ${NAMES[who()]}`, `${PROGRAMS[who()]} opens its own sign-in. Your task then goes on by itself.`,
        agent?.waiting ? make("p", "busy", "Waiting for your sign-in") : act(button("btn", "agent-go", "Sign in", () => app.signIn(who()))))];
      case "limit": return [you, end(t.until ? `It starts again at ${clock(t.until)}` : "It starts again by itself", "You don’t need to do anything. The computer has to be on and awake.",
        act(button("btn alt", "stop-task", "Don’t start it again", () => app.act("cancel"))))];
      case "away": return [you, live("Waiting for an answer. It goes on by itself.", button("link", "stop-task", "Stop", () => app.act("cancel")))];
      case "asks": return [you, end("Look at what it asks", "The question and your task are on the next page.", act(page))];
      case "stopped": return [you, end("What now?", "You can write it again, or something else.", act(button("btn", "first-again-2", "Start again", () => app.go("first"))))];
    }
  }

  const NAV: Record<Task["stage"], [string, string, string]> = {
    soon: ["Working", "", ""], running: ["Working", "", ""], away: ["Waiting", "", ""], stopped: ["Done", "", "Stopped"], off: ["Waiting", "", "Stopped"],
    need: ["Needs you", "need", "Choose"], unstarted: ["Needs you", "need", "Try again"], signin: ["Needs you", "need", "Sign in"], asks: ["Needs you", "need", "Answer"],
    limit: ["Waiting", "", ""], checked: ["Done", "pass", "Checked"], unchecked: ["Needs you", "need", "Not checked"],
  };

  function taskPage(t: Task): void {
    const [head, hint] = HEAD[t.stage](t);
    text("promise", head);
    text("hint", hint);
    text("title", t.title);
    part("lists", [t.stage, t.title, t.until, t.daily, t.confirm], () => {
      const row = (group: string, cls: string, note: string) => [make("h2", "", `${group} 1`), make("div", `row ${cls}`, make("b", "", t.title), make("span", "", note))];
      const [group, cls, note] = t.stage === "unchecked" && !t.confirm && t.offer === null ? [t.until ? "Waiting" : "Done", "", "Not checked"] : NAV[t.stage];
      return [...row(group, cls, t.stage === "limit" ? clock(t.until) : note), ...(t.daily ? row("Waiting", "", t.daily) : [])];
    });
    const { list, ...rest } = t;
    const drawn = part("talk", ["task", rest, list.length, v.agents, v.folder, v.details, pick, sheet], () => talk(t));
    part("desk", [t.stage, t.proof, list, sheet], () => sheets(t));
    const was = before?.task?.stage;
    if (drawn && t.stage !== was && document.activeElement !== $("more")) $("promise").focus({ preventScroll: true });
    if (t.stage !== was && was) text("said", head.replace("\n", " "));
    if (drawn && t.offer) $("flow").scrollTo({ top: $("flow").scrollHeight, behavior: "smooth" });
  }

  function sheets(t: Task): Node[] {
    const p = t.proof;
    const all: [typeof sheet, string, string, () => Node[]][] = [];
    if (t.list.length)
      all.push(["list", "The list that it gets", clock(t.sentAt), () => [
        make("h2", "", (t.list[0] ?? "").split(/: |\. /)[0] ?? ""), quiet("Exactly this, and nothing else from your computer. The app made it, and no file was opened."), make("pre", "", t.list.slice(1).join("\n"))]]);
    if (p?.ok && t.stage === "checked")
      all.push(["proof", "How this was checked", "Passed", () => [
        make("h2", "proven", p.proof), quiet(p.how), make("dl", "", ...p.facts.flatMap(([a, b]) => [make("dt", "", a), make("dd", "", b)]))]]);
    const front = all.find(([id]) => id === sheet) ?? null;
    const order = [...all.filter((s) => s !== front), ...(front ? [front] : [])];
    return order.map(([id, title, note, face]) => {
      const tab = button("tab", `tab-${id}`, "", () => ((sheet = id), draw()));
      tab.append(make("b", "", title), make("span", "", note));
      tab.setAttribute("aria-expanded", String(id === front?.[0]));
      return make("section", id === front?.[0] ? "sheet front" : "sheet", tab, ...(id === front?.[0] ? [make("div", "face", ...face())] : []));
    });
  }

  // --- Settings ------------------------------------------------------------------------------------

  function agentRow(a: Agent): Node[] {
    const says = { ready: "Found and signed in", signed_out: "Found, not signed in", missing: "Not on this computer", broken: "Found, but it does not start" }[a.state];
    const row = make("div", "ag", make("b", "", a.label), ...(a.version ? [make("small", "", a.version)] : []), make("span", a.state === "ready" ? "ok" : "", says));
    if (a.state === "ready") return [row];
    const signIn = a.state === "signed_out";
    row.append(a.waiting ? make("span", "busy", "Waiting") : button("btn alt", `agent-${a.id}`, signIn ? "Sign in" : "Install", () => (signIn ? app.signIn(a.id) : app.install(a.id))));
    return [row, quiet(signIn ? `Opens ${a.maker}’s own sign-in. This app never sees your password.` : `Opens the page of ${a.maker}. This list updates by itself when it is there.`)];
  }

  function settings(): void {
    const on = v.state.kind !== "off";
    const paused = v.state.kind === "paused" || v.state.kind === "pausing";
    text("state", v.state.text);
    text("pause", !on ? "Start" : paused ? "Go on" : "Pause");
    text("pause-note", !on ? "Nothing runs until you start it." : paused ? "What waits starts again." : "What runs is finished. No new task starts.");
    $("stop-row").hidden = !on;
    $("stop").hidden = v.stopping;
    $("stop-ask").hidden = !v.stopping;
    const n = v.state.working;
    text("stop-what", `${n === 1 ? "1 task is" : `${n} tasks are`} running. It is cut off now, and starts again when you press “Start”.`);
    for (const id of ["pause", "stop", "stop-yes"]) $<HTMLButtonElement>(id).disabled = v.state.kind === "starting";
    $<HTMLButtonElement>("awake").disabled = !on;
    $("keep").setAttribute("aria-checked", String(v.keepRunning));
    $("awake").setAttribute("aria-checked", String(v.keepAwake));
    $("login").setAttribute("aria-checked", String(v.startAtLogin));
    text("awake-now", v.awakeProblem ? `This does not work here: ${v.awakeProblem} ` : v.awakeNow ? "Keeping it awake now. " : "");
    part("settings-agents", v.agents, () => (v.agents ?? []).flatMap(agentRow));
    text("settings-folder", v.folder);
    text("link-problem", v.problem ?? "");
  }

  // --- An update -----------------------------------------------------------------------------------

  function update(): void {
    const { version, state, to, why, running } = v.update;
    const tasks = running === null ? "your work" : running === 1 ? "1 task" : `${running} tasks`;
    const ready = running === null ? "The background program is just starting, so it is not known yet whether work runs. The update can wait for that. Or it starts now: what runs is cut off, and starts again after the update." : running ? `${tasks} still ${running === 1 ? "runs" : "run"}. The update can wait for that. Or it starts now: what runs is cut off, and starts again after the update.` : "Nothing runs. The app closes, and opens again after about a minute.";
    text("version", `Version ${version}`);
    text("update-says", {
      none: "An update is a file that you got from the people who make this app. It is checked before it is used, and it never cuts off work without asking.",
      checking: "Checking the file…", refused: why ?? "",
      ready: `${to} is proven to be an update of this app. ${ready} Your data stays, and is copied first if its form changes.`,
      waiting: `${to} starts when ${tasks} ${running === null || running === 1 ? "is" : "are"} finished. No new task starts until then.`,
      installing: `${to} is being installed. The app closes now, and opens again.`,
      done: `Updated to ${version}. Your data is where it was.`,
      failed: `The update to ${to} did not work. You still have ${version}, and nothing was lost.`,
    }[state ?? "none"]);
    const go = (words: string, what: "choose" | "install" | "cut" | "cancel", cls = "btn alt") => button(cls, `update-${what}`, words, () => app.update(what));
    part("update-acts", [state, running !== 0], () => {
      if (state === "checking" || state === "installing") return [];
      if (state === "ready") return [running !== 0 ? go("When it is finished", "install", "btn") : go("Update now", "install", "btn"), ...(running !== 0 ? [go("Now", "cut")] : []), go("Not now", "cancel")];
      if (state === "waiting") return [go("Don’t wait", "cut"), go("Not now", "cancel")];
      return [go("Choose the file", "choose")];
    });
    const note = { ready: `Update to ${to} is ready`, waiting: `Update to ${to} waits for ${tasks}`, done: `Updated to ${version}`, failed: "The update did not work" } as Partial<Record<string, string>>;
    const says = note[state ?? ""] ?? "";
    $("update-note").hidden = !says;
    text("update-note", says);
  }

  // --- Places --------------------------------------------------------------------------------------

  const present = () => v.places.list.find((p) => p.id === v.places.at);
  let asking = false; // whether to remove it

  function places(): void {
    const { list, at, panel, busy, problem } = v.places;
    const here = present();
    const remote = !!here?.address;
    part("places", [list, at, panel], () =>
      list.map((p) => {
        const now = p.id === at;
        // The present server leads to its name and to "Remove". Any other one is opened.
        const made = button("", `place-${p.id}`, "", () => (now && !panel ? app.panel("manage") : app.place(p.id)));
        made.append(make("span", "", p.name), ...(p.address && (now || p.address !== p.name) ? [make("small", "", p.address)] : []));
        if (now) made.setAttribute("aria-current", "true");
        if (now && remote && !panel) made.title = "Its name, and how to remove it";
        return made;
      }));
    $("add-place").hidden = panel === "add";
    $("adding").hidden = panel !== "add";
    $("managing").hidden = panel !== "manage";
    $("elsewhere").hidden = !!panel || !remote;
    $("reaching").hidden = !busy;
    text("reaching", busy ? `Opening ${here?.name ?? ""}…` : "");
    $("unreached").hidden = busy || !problem;
    text("unreached-name", `${here?.name ?? ""} does not open.`);
    text("unreached-why", problem ?? "");
    text("add-problem", panel === "add" ? (problem ?? "") : "");
    text("add-go", busy ? "Asking…" : "Add it");
    $<HTMLButtonElement>("add-go").disabled = busy;
    text("managing-title", here?.name ?? "");
    text("managing-address", here?.address ?? "");
    if (panel !== "manage") asking = false;
    $("remove").hidden = asking;
    $("remove-ask").hidden = !asking;
    text("remove-what", `Remove ${here?.name ?? ""}? To use it again you add its address and sign in again.`);
    const was = before?.places;
    if (was?.panel === panel && was.at === at) return;
    if (panel === "add") {
      $<HTMLFormElement>("add-form").reset();
      $("address").focus();
    }
    if (panel === "manage") {
      $<HTMLInputElement>("new-name").value = here?.name ?? "";
      $("managing-title").focus();
    }
  }

  // -------------------------------------------------------------------------------------------------

  let before: View | null = null;
  function draw(): void {
    places();
    update();
    // Everything below is of this computer. It goes on, and is not shown while the person is elsewhere.
    const here = v.places.at === "here" && !v.places.panel;
    const own = v.screen === "first" || v.screen === "task";
    document.body.dataset.at = v.places.panel ?? (here ? "here" : "server");
    document.body.dataset.screen = v.screen;
    document.body.dataset.stage = v.screen === "task" ? (v.task?.stage ?? "") : "";
    const from = !$("ask").hidden && before?.screen === "first" ? task.getBoundingClientRect() : null;
    $("first").hidden = !own || !here;
    $("first").classList.toggle("bare", v.screen === "first" || v.task?.stage === "need");
    $("ask").hidden = $("skip").hidden = v.screen !== "first";
    for (const id of ["starting", "settings"]) $(id).hidden = v.screen !== id || !here;
    $("failed").hidden = v.phase !== "failed";
    $("off").hidden = v.phase !== "off";
    $("getting").hidden = v.phase === "failed" || v.phase === "off";
    text("details", v.details);
    text("getting", v.phase === "slow" ? "This takes longer than usual…" : "Getting ready…");
    if (v.screen === "first") first();
    if (v.screen === "task" && v.task) taskPage(v.task);
    settings();

    if (v.screen !== before?.screen && here) {
      if (v.screen === "first") task.focus({ preventScroll: true });
      if (v.screen === "settings") $("settings-title").focus();
      if (v.screen === "task") {
        task.value = "";
        sheet = "proof";
        const to = document.querySelector(".you p");
        // The task slides out of its field to its place on the line. Nothing else moves.
        if (from && to && !matchMedia("(prefers-reduced-motion: reduce)").matches) {
          const at = to.getBoundingClientRect();
          to.animate([{ transform: `translate(${from.left - at.left}px, ${from.top - at.top}px)` }, { transform: "none" }], { duration: 260, easing: "cubic-bezier(.2,.8,.2,1)" });
        }
      }
    }
    if (v.screen === "starting" && v.phase === "failed" && before?.phase !== "failed") $("again").focus();
    before = v;
  }

  function show(now: View): void {
    const start = !before;
    v = now;
    if (start || before?.screen !== "first") chosen = v.draft.example;
    $("line").classList.toggle("draw", v.screen === "first" && v.phase === "ready" && !nobody());
    draw();
  }

  const click = (id: string, work: () => unknown) => $(id).addEventListener("click", () => void work());
  /** Enter sends, Shift and Enter makes a new line. */
  function sends(form: string, field: HTMLTextAreaElement, work: (words: string) => unknown): void {
    $(form).addEventListener("submit", (e) => {
      e.preventDefault();
      if (field.value.trim()) void work(field.value);
      else field.focus();
    });
    field.addEventListener("keydown", (e) => {
      if (e.key !== "Enter" || e.shiftKey || e.isComposing) return;
      e.preventDefault();
      $<HTMLFormElement>(form).requestSubmit();
    });
  }
  sends("form", task, (words) => app.firstTask(words, chosen));
  sends("say", $<HTMLTextAreaElement>("more"), async (words) => {
    await app.say(words);
    $<HTMLTextAreaElement>("more").value = "";
  });
  task.addEventListener("input", () => changed(v.examples.find((e) => e.text === task.value.trim())?.id ?? null));

  click("skip", () => app.go("page"));
  click("new", () => app.go("page"));
  click("to-settings", () => app.go("settings"));
  click("settings-choose", () => app.chooseFolder());
  click("back", () => app.go(v.task && v.task.offer !== null ? "task" : "page"));
  click("first-again", () => app.go("first"));
  click("again", () => app.act("start"));
  click("start", () => app.act("start"));
  click("pause", () => app.act(v.state.kind === "off" ? "start" : /^pau/.test(v.state.kind) ? "resume" : "pause"));
  click("stop", () => app.act("stop"));
  click("stop-yes", () => app.act("stop-yes"));
  click("stop-no", () => app.act("stop-no"));
  click("keep", () => app.set("keepRunning", !v.keepRunning));
  click("awake", () => app.set("keepAwake", !v.keepAwake));
  click("login", () => app.set("startAtLogin", !v.startAtLogin));
  $("connect").addEventListener("submit", (e) => {
    e.preventDefault();
    const field = $<HTMLInputElement>("link");
    void app.connect(field.value);
    field.value = "";
  });
  addEventListener("keydown", (e) => {
    if (e.key === "Escape" && before?.screen === "settings") void (v.stopping ? app.act("stop-no") : $("back").click());
  });

  click("add-place", () => app.panel("add"));
  click("update-note", async () => {
    await app.go("settings");
    $("update-row").scrollIntoView({ block: "center" });
  });
  click("add-no", () => app.panel(null));
  click("manage-back", () => app.panel(null));
  click("to-manage", () => app.panel("manage"));
  click("reach-again", () => app.place(v.places.at));
  const ask = (yes: boolean) => {
    asking = yes;
    draw();
    $(yes ? "remove-no" : "remove").focus();
  };
  click("remove", () => ask(true));
  click("remove-no", () => ask(false));
  click("remove-yes", () => app.removePlace(v.places.at));
  $("add-form").addEventListener("submit", (e) => {
    e.preventDefault();
    void app.addPlace($<HTMLInputElement>("address").value, $<HTMLInputElement>("place-name").value);
  });
  $("rename-form").addEventListener("submit", (e) => {
    e.preventDefault();
    void app.renamePlace(v.places.at, $<HTMLInputElement>("new-name").value);
  });
  addEventListener("keydown", (e) => {
    if (e.key === "Escape" && v.places.panel) void app.panel(null);
  });
  app.onBar(() => document.querySelector<HTMLElement>("#places [aria-current]")?.focus());

  app.onView(show);
  void app.ready();
  document.documentElement.dataset.script = "ran";
}
