/** Servers for the tests of places: a real hosted one of ours, one that tries everything, and one with a bad certificate. */
import { execFileSync, spawn } from "node:child_process";
import { mkdirSync } from "node:fs";
import { createServer, type IncomingMessage, type RequestListener, type Server } from "node:http";
import { createServer as createTls } from "node:https";
import type { AddressInfo } from "node:net";
import { join } from "node:path";
import type { TestContext } from "node:test";
import { freePort, PYTHON, until, type Place } from "./help.js";

/** `worker web --hosted` with its own data folder, as an operator starts it. `invite` makes one account. */
export async function hosted(t: TestContext, p: Place, name = "server") {
  const home = join(p.root, name);
  mkdirSync(home);
  const port = await freePort();
  const worker = ["-I", "-u", "-X", "utf8", "-m", "theworker_harness.cli", "--home", home, "web", "--hosted"];
  const invite = () => execFileSync(PYTHON, [...worker, "--invite"], { encoding: "utf8", windowsHide: true }).trim();
  const code = invite(); // first, so that the data is made by one process
  const child = spawn(PYTHON, [...worker, "--port", String(port)], { cwd: home, stdio: "ignore", windowsHide: true });
  t.after(() => child.kill());
  const address = `http://127.0.0.1:${port}/`;
  await until("the hosted server", 60, () => fetch(`${address}api/about`).then((r) => r.ok, () => false));
  return { home, port, address, code, stop: () => child.kill() };
}

const listen = async (t: TestContext, server: Server) => {
  await new Promise<void>((r) => server.listen(0, "127.0.0.1", r));
  t.after(() => (server.closeAllConnections(), server.close()));
  return (server.address() as AddressInfo).port;
};

export const ABOUT = { what: "theworker", speaks: 1, hosted: true };

/** A server that says what a test wants it to say. `asked` has every request that reached it. */
export async function server(t: TestContext, answer: RequestListener) {
  const asked: string[] = [];
  const made = createServer((q: IncomingMessage, a) => {
    asked.push(`${q.method} ${q.url}`);
    answer(q, a);
  });
  made.on("upgrade", (q, socket) => (asked.push(`ws ${q.url}`), socket.destroy()));
  made.on("connection", () => asked.push("connection"));
  const port = await listen(t, made);
  return { port, address: `http://127.0.0.1:${port}/`, asked };
}

/** A key and a certificate that nobody has signed, made by the Python of the app. */
const CERTIFICATE = `
import datetime as d
from cryptography import x509
from cryptography.x509.oid import NameOID
from cryptography.hazmat.primitives import hashes, serialization as s
from cryptography.hazmat.primitives.asymmetric import ec
key = ec.generate_private_key(ec.SECP256R1()); name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "localhost")])
now = d.datetime.now(d.UTC)
made = (x509.CertificateBuilder().subject_name(name).issuer_name(name).public_key(key.public_key()).serial_number(7)
  .not_valid_before(now - d.timedelta(days=1)).not_valid_after(now + d.timedelta(days=5))
  .add_extension(x509.SubjectAlternativeName([x509.DNSName("localhost")]), False).sign(key, hashes.SHA256()))
print(key.private_bytes(s.Encoding.PEM, s.PrivateFormat.PKCS8, s.NoEncryption()).decode() + made.public_bytes(s.Encoding.PEM).decode())`;

export async function unsigned(t: TestContext, answer: RequestListener) {
  const make = () => execFileSync(PYTHON, ["-I", "-c", CERTIFICATE], { encoding: "utf8", windowsHide: true }).replaceAll("\r", "");
  const pem = make();
  const made = createTls({ key: pem, cert: pem }, answer);
  const port = await listen(t, made as unknown as Server);
  /** From now on it shows another certificate, as after a break-in or on another computer. */
  const renew = () => {
    const other = make();
    made.setSecureContext({ key: other, cert: other });
    made.closeAllConnections();
  };
  return { port, address: `https://localhost:${port}/`, certificate: pem.slice(pem.indexOf("-----BEGIN CERTIFICATE")).trim(), renew };
}
