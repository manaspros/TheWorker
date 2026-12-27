/** A throwaway app: its own data, its own harness home, a free port. */
import { existsSync, linkSync, mkdirSync, mkdtempSync, readFileSync, writeFileSync } from "node:fs";
import { randomBytes } from "node:crypto";
import { createServer, type AddressInfo } from "node:net";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { call, signIn, type Session, type TaskRow } from "../src/client.js";
import { Harness, isAlive } from "../src/harness.js";

export const ROOT = join(__dirname, "..", "..");
export const PYTHON = join(ROOT, "var", "runtime-4", "runtime", process.platform === "win32" ? "python.exe" : "bin/python3");

export const freePort = () =>
  new Promise<number>((resolve) => {
    const probe = createServer().listen(0, "127.0.0.1", () => {
      const { port } = probe.address() as AddressInfo;
      probe.close(() => resolve(port));
    });
  });

/**
 * A stand-in for Claude Code, installed as npm does it. It answers in the real format and costs nothing.
 * Files beside it change what it does: `seconds`, `wrong` (an answer that does not hold), `lazy` (says it is done and writes nothing), `limit`, `refused`.
 */
const FAKE = `const fs=require("fs"),path=require("path");const at=(f)=>path.join(__dirname,f),args=process.argv.slice(2).join(" ");
const has=(f)=>fs.existsSync(at(f));fs.appendFileSync(at("asked.txt"),args.slice(0,40)+"\\n");
if(args==="--version")console.log("2.9.9 (Claude Code)");
else if(args==="auth status")console.log(JSON.stringify({loggedIn:has("signed-in"),authMethod:"claude.ai",email:"someone@example.com"}));
else if(args==="auth login")setTimeout(()=>{fs.writeFileSync(at("signed-in"),"");fs.rmSync(at("refused"),{force:true})},1200);
else{const say=(o)=>console.log(JSON.stringify(o));say({type:"system",subtype:"init",session_id:"s1",model:"stand-in",mcp_servers:[]});
const end=(result,bad)=>say({type:"result",subtype:"success",is_error:!!bad,result,session_id:"s1",total_cost_usd:0,usage:{input_tokens:bad?0:1,output_tokens:bad?0:1}});
const seconds=has("seconds")?Number(fs.readFileSync(at("seconds"),"utf8")):3;
setTimeout(()=>{
if(has("refused"))return end("Not logged in · Please run /login",true);
if(has("limit")){say({type:"rate_limit_event",rate_limit_info:{status:"rejected",resetsAt:Number(fs.readFileSync(at("limit"),"utf8"))}});return end("You've hit your session limit",true)}
let text="The folder is empty. I changed nothing.";
if(path.basename(path.dirname(process.cwd()))==="dinners"){text="I am done. The answer is in the file.";
if(!has("lazy"))fs.writeFileSync("answer.json",JSON.stringify({intro:"Three dinners.",dinners:["Soup","Rice","Pasta"].map((name)=>({name,minutes:20,needs:["onions"]})),to_buy:["onions"],outro:""}))}
if(fs.existsSync("list.txt")&&!has("lazy")){const n=fs.readFileSync("list.txt","utf8").trim().split("\\n").length-1;
const answer=path.basename(path.dirname(process.cwd()))==="downloads"
?{intro:"Two kinds of files take most of the space, and you probably don’t need them any more:",groups:[{name:"Setup files that were needed only once",items:has("wrong")?[999]:[1,2]},{name:"Videos from last year",items:[3]}],outro:"I would keep the letters and the pictures."}
:{intro:"You could do without one of them.",apps:Array.from({length:n},(_,i)=>({item:i+1,what:"It opens faster when it is already there.",needed:i>0})),outro:""};
fs.writeFileSync("answer.json",JSON.stringify(answer));text="I am done. The answer is in the file."}
say({type:"assistant",message:{content:[{type:"text",text}]}});end(text)},seconds*1000)}`;

export function install(p: { programs: string }, signedIn: boolean): void {
  writeFileSync(join(p.programs, "cli.js"), FAKE);
  if (signedIn) writeFileSync(join(p.programs, "signed-in"), "");
  writeFileSync(join(p.programs, "claude.cmd"), '@ECHO off\r\n"%dp0%\\node.exe" "%dp0%\\cli.js" %*\r\n');
}

const FILES = ["editor-setup.exe", "printer-driver.zip", "holiday-2025.mp4", "letter.pdf"];

/** `ready`: as after a first start. Otherwise the first start is shown. */
export async function place(claude: "ready" | "signed_out" | "missing" = "missing", begun = true) {
  const root = mkdtempSync(join(tmpdir(), "worker-app-"));
  const at = (name: string) => join(root, name);
  const [data, home, work, programs, downloads, starts] = [at("app"), at("home"), at("work"), at("programs"), at("downloads"), at("starts")];
  for (const folder of [data, home, programs, downloads, starts]) mkdirSync(folder);
  const megabytes = [24, 11, 7, 2, 1, 1, 1, 1, 1, 1, 1, 1];
  megabytes.forEach((n, i) => writeFileSync(join(downloads, FILES[i] ?? `picture-${i}.jpg`), Buffer.alloc(n * 1_000_000)));
  for (const name of ["Cloud folder", "Music player", "Password store", "Printer helper"]) writeFileSync(join(starts, `${name}.lnk`), "");
  linkSync(process.execPath, join(programs, "node.exe"));
  if (claude !== "missing") install({ programs }, claude === "ready");
  writeFileSync(join(home, "config.toml"), "[engines.codex]\nenabled = false\n");
  if (begun) {
    mkdirSync(work);
    writeFileSync(join(data, "settings.json"), JSON.stringify({ begun: true, over: true }));
  }
  const port = await freePort();
  const token = randomBytes(32).toString("base64url"); // the app keeps its own encrypted, which a test cannot open
  const env = {
    WORKER_APP_TOKEN: token,
    WORKER_APP_QUIET: "1",
    WORKER_APP_DATA: data,
    WORKER_APP_HOME: home,
    WORKER_APP_PORT: String(port),
    WORKER_APP_FOLDER: work,
    WORKER_APP_PROGRAMS: programs,
    WORKER_APP_DOWNLOADS: downloads,
    WORKER_APP_STARTS: starts,
  };
  return { root, data, home, work, programs, downloads, port, token, env };
}
export type Place = Awaited<ReturnType<typeof place>>;

/** What the app would have done to this computer: a browser, a login item, staying awake. */
export const quietLog = (p: Place) => (existsSync(join(p.data, "quiet.log")) ? readFileSync(join(p.data, "quiet.log"), "utf8").trim().split("\n") : []);
export const times = (p: Place): Record<string, number> =>
  !existsSync(join(p.data, "app.log")) ? {} : Object.fromEntries(readFileSync(join(p.data, "app.log"), "utf8").trim().split("\n").map((l) => [l.split(" ")[1], Number(l.split(" ")[0])]));

export const pidOf = (p: Place) => (JSON.parse(readFileSync(join(p.data, "harness.json"), "utf8")) as { pid: number } | null)?.pid ?? null;

export async function enter(p: Place): Promise<Session> {
  const started = JSON.parse(readFileSync(join(p.data, "harness.json"), "utf8")) as { port: number } | null;
  const session = started && (await signIn(started.port, p.token));
  if (!session) throw new Error("the harness does not answer");
  return session;
}

/** A plain command that writes its start and its end to a file. No model, no engine. */
export async function demoTask(s: Session, p: Place, seconds: number): Promise<string> {
  const script = `import time,os\nf=open('demo.txt','a')\nprint('start',os.getpid(),time.time(),file=f,flush=True)\ntime.sleep(${seconds})\nprint('end',time.time(),file=f,flush=True)\n`;
  writeFileSync(join(p.work, "demo.py"), script);
  const form = { goal: "Demo command", workspace: p.work, run: [`"${PYTHON}" demo.py`] };
  return (await call<{ id: string }>(s, "api/tasks", form)).id;
}
export const task = (s: Session, id: string) => call<TaskRow>(s, `api/tasks/${id}`);

export const lines = (p: Place): string[] => {
  try {
    return readFileSync(join(p.work, "demo.txt"), "utf8").trim().split("\n");
  } catch {
    return [];
  }
};

export async function until<T>(what: string, seconds: number, look: () => T | Promise<T>): Promise<NonNullable<T>> {
  const end = Date.now() + seconds * 1000;
  while (Date.now() < end) {
    const found = await look();
    if (found) return found;
    await new Promise((r) => setTimeout(r, 100));
  }
  throw new Error(`waited ${seconds} s for ${what}`);
}

/** Ends the harness of this place only, by its process ID and start time. */
export async function cleanUp(p: Place): Promise<void> {
  const starter = () => Promise.reject(new Error("not here"));
  const harness = new Harness({ data: p.data, home: p.home, port: p.port, starter, keep: { make: () => p.token, seal: () => null, open: () => p.token } });
  // A test can end while the harness still starts, and then it does not answer yet.
  const pid = existsSync(join(p.data, "harness.json")) ? pidOf(p) : null;
  for (let i = 0; pid && isAlive(pid) && i < 100; i++) {
    if (await harness.attach()) return harness.end(); // not a stop: a later start of this place works
    await new Promise((r) => setTimeout(r, 300));
  }
}
