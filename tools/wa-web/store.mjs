// Keeps the WhatsApp link's login (./auth) in a free Supabase table, so a host that forgets its files (Render's
// free plan after it sleeps, or a redeploy) comes back already linked: no new QR scan.
//
// On only when all three are set (render.yaml sets them; the Mac leaves them empty and keeps ./auth on disk):
//   WA_STORE_URL     https://<project>.supabase.co, with WA_STORE_KEY its publishable (anon) key
//   WA_STORE_TOKEN   a long random text: the first one ever used owns the stored login (supabase function)
//   WA_AUTH_KEY      a long random text: the login is AES-256-GCM encrypted with it before it leaves this machine
// The table has no read access of its own: only the two functions wa_auth_get / wa_auth_put, which check the
// token. See docs/HOSTING.md ("WhatsApp stays linked").
import crypto from "node:crypto";
import fs from "node:fs";
import path from "node:path";

const URL_ = (process.env.WA_STORE_URL || "").replace(/\/$/, "");
const KEY = process.env.WA_STORE_KEY || "";
const TOKEN = process.env.WA_STORE_TOKEN || "";
const SECRET = process.env.WA_AUTH_KEY || "";
const NAME = process.env.WA_STORE_NAME || "auth";

export const storeOn = () => Boolean(URL_ && KEY && TOKEN && SECRET);

const aesKey = () => crypto.createHash("sha256").update(SECRET).digest();

export function seal(obj) {
  const iv = crypto.randomBytes(12);
  const c = crypto.createCipheriv("aes-256-gcm", aesKey(), iv);
  const body = Buffer.concat([c.update(JSON.stringify(obj), "utf8"), c.final()]);
  return Buffer.concat([iv, c.getAuthTag(), body]).toString("base64");
}

export function open(blob) {
  const raw = Buffer.from(blob, "base64");
  const d = crypto.createDecipheriv("aes-256-gcm", aesKey(), raw.subarray(0, 12));
  d.setAuthTag(raw.subarray(12, 28));
  return JSON.parse(Buffer.concat([d.update(raw.subarray(28)), d.final()]).toString("utf8"));
}

async function rpc(fn, args) {
  const r = await fetch(`${URL_}/rest/v1/rpc/${fn}`, {
    method: "POST",
    headers: { apikey: KEY, Authorization: `Bearer ${KEY}`, "Content-Type": "application/json" },
    body: JSON.stringify({ token: TOKEN, key: NAME, ...args }),
  });
  if (!r.ok) throw new Error(`${fn}: ${r.status} ${(await r.text()).slice(0, 200)}`);
  const text = await r.text();
  return text ? JSON.parse(text) : null;
}

// every file of the auth folder, as {name: base64}
function snapshot(dir) {
  if (!fs.existsSync(dir)) return {};
  const out = {};
  for (const f of fs.readdirSync(dir).sort()) {
    const p = path.join(dir, f);
    if (fs.statSync(p).isFile()) out[f] = fs.readFileSync(p).toString("base64");
  }
  return out;
}

let lastHash = "";
const hashOf = (snap) => crypto.createHash("sha256").update(JSON.stringify(snap)).digest("hex");

// Before connecting: bring the saved login back when this machine has none.
export async function restore(dir) {
  if (!storeOn()) return false;
  if (fs.existsSync(path.join(dir, "creds.json"))) return false; // a login on disk wins
  try {
    const blob = await rpc("wa_auth_get", {});
    if (!blob) return console.log("WhatsApp login store: nothing saved yet (scan the QR once)"), false;
    const files = open(blob);
    if (!files["creds.json"]) return console.log("WhatsApp login store: no login saved (scan the QR once)"), false;
    fs.mkdirSync(dir, { recursive: true });
    for (const [name, b64] of Object.entries(files)) {
      if (name.includes("/") || name.includes("..")) continue;
      fs.writeFileSync(path.join(dir, name), Buffer.from(b64, "base64"));
    }
    lastHash = hashOf(files);
    console.log(`WhatsApp login store: restored ${Object.keys(files).length} files, no QR needed`);
    return true;
  } catch (e) {
    console.log(`WhatsApp login store: could not restore (${e.message}); scan the QR if asked`);
    return false;
  }
}

// After a change: save the folder if it differs from what was last saved. Never throws.
export async function save(dir) {
  if (!storeOn()) return;
  const snap = snapshot(dir);
  if (!snap["creds.json"]) return; // not linked yet: nothing worth keeping
  const h = hashOf(snap);
  if (h === lastHash) return;
  try {
    await rpc("wa_auth_put", { blob: seal(snap) });
    lastHash = h;
  } catch (e) {
    console.log(`WhatsApp login store: could not save (${e.message}); will try again`);
  }
}

// Logged out from the phone: the saved login is no good any more, so a restart shows a fresh QR.
export async function forget() {
  if (!storeOn()) return;
  try {
    await rpc("wa_auth_put", { blob: seal({}) });
    lastHash = "";
  } catch (e) {
    console.log(`WhatsApp login store: could not clear (${e.message})`);
  }
}

// Saves every `everyMs` while running (only when something changed), and once more at shutdown.
export function keepSaving(dir, everyMs = 15000) {
  if (!storeOn()) return;
  setInterval(() => void save(dir), everyMs).unref();
  for (const sig of ["SIGTERM", "SIGINT"]) {
    process.once(sig, () => save(dir).finally(() => process.exit(0)));
  }
}
