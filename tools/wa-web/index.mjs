// Dhadkan's built-in WhatsApp link.
//
// Links to your own WhatsApp as a "linked device" (like WhatsApp Web) and lets Dhadkan send through it:
//   POST http://127.0.0.1:8650/send   {"to": "+91...", "text": "...", "media": [{"path", "mime", "caption"}]}
//   GET  http://127.0.0.1:8650/status -> {"ready": true, "me": "91..."}
//   GET  http://127.0.0.1:8650/qr     -> {"ready": false, "qr": "<text to draw as a QR>"} (Dhadkan's /whatsapp/link page)
// Messages go out from your number, instantly, already in the owner's language (Dhadkan writes them).
// Replies (text) are forwarded to Dhadkan at DHADKAN_URL/webhooks/waweb, so "1" / "2" / "3" show on the website.
// Sending to your own number works too (it lands in "Message yourself"; type the reply there), but your phone
// won't ring for it, so for a demo send to a second phone.
//
// Run:  cd tools/wa-web && npm install && npm start   (scan the QR once; the login is kept in ./auth)
//
// Safety:
//   * Listens on 127.0.0.1 only. WA_WEB_TOKEN (read from Dhadkan's .env) is required on every call when set.
//   * At least WA_WEB_GAP_MS (default 3000 ms) between messages, and at most WA_WEB_CAP (default 30) per hour,
//     to lower the risk of WhatsApp flagging the number. This is an unofficial link: WhatsApp can still ban it.
//   * Forwards only new text messages from Dhadkan's own contacts (.env numbers) to Dhadkan on this computer;
//     other chats and groups are ignored. Nothing is stored or sent anywhere else.
import http from "node:http";
import fs from "node:fs";
import { fileURLToPath } from "node:url";
import makeWASocket, {
  DisconnectReason,
  downloadMediaMessage,
  fetchLatestBaileysVersion,
  useMultiFileAuthState,
} from "@whiskeysockets/baileys";
import pino from "pino";
import qrcode from "qrcode-terminal";
import { forget, keepSaving, restore, storeOn } from "./store.mjs";

// Dhadkan's .env (two folders up) fills in anything not set in this terminal, e.g. WA_WEB_TOKEN
const dotenv = fileURLToPath(new URL("../../.env", import.meta.url));
if (fs.existsSync(dotenv)) {
  for (const line of fs.readFileSync(dotenv, "utf-8").split(/\r?\n/)) {
    const m = line.match(/^\s*([A-Z0-9_]+)\s*=\s*(.*?)\s*$/);
    if (m && !line.trim().startsWith("#") && !process.env[m[1]]) process.env[m[1]] = m[2].replace(/^["']|["']$/g, "");
  }
}
const PORT = Number(process.env.WA_WEB_PORT || 8650);
const TOKEN = process.env.WA_WEB_TOKEN || "";
const GAP_MS = Number(process.env.WA_WEB_GAP_MS || 3000);
const CAP = Number(process.env.WA_WEB_CAP || 30);
// Only replies from Dhadkan's own contacts reach Dhadkan; a friend's message is never forwarded or answered.
// Numbers come from .env (DHADKAN_PHONE_*, DHADKAN_SUPERVISOR_*, DHADKAN_MECHANIC_*, OWNER_PHONE,
// DHADKAN_DEMO_TO) plus WA_WEB_ALLOW (comma-separated), anyone Dhadkan has alerted since this started (e.g.
// the number typed in Demo mode), and your own "Message yourself" chat.
const ALLOWED = new Set(
  Object.entries(process.env)
    .filter(([k]) => /^(DHADKAN_(PHONE|SUPERVISOR|MECHANIC)_\w+|OWNER_PHONE|DHADKAN_DEMO_TO|WA_WEB_ALLOW)$/.test(k))
    .flatMap(([, v]) => String(v).split(","))
    .map((v) => v.replace(/\D/g, ""))
    .filter((d) => d.length >= 10),
);
const DHADKAN_URL = (process.env.DHADKAN_URL || "http://127.0.0.1:8600").replace(/\/$/, "");
const AUTH_DIR = fileURLToPath(new URL("./auth", import.meta.url));

let sock = null;
let ready = false;
let lastQr = null; // the QR WhatsApp wants scanned now, for a server with no terminal to show it in
let lastSend = 0;
const sentAt = []; // timestamps in the last hour
const sentIds = new Set(); // our own messages, so a reply typed in "Message yourself" isn't mistaken for one
// What we sent, by message id. When a phone can't decrypt a message it asks this device to send it again; if we
// can't hand the message back, it stays "Waiting for this message. This may take a while." on that phone.
const sentMsgs = new Map();
const remember = (sent) => {
  if (!sent?.key?.id) return null;
  sentIds.add(sent.key.id);
  if (sent.message) sentMsgs.set(sent.key.id, sent.message);
  while (sentMsgs.size > 500) sentMsgs.delete(sentMsgs.keys().next().value);
  return sent.key.id;
};
const bare = (id) => String(id || "").split(":")[0].split("@")[0];
// WhatsApp may address a chat by a private "lid" instead of the phone number; use the number when given
const phoneOf = (key) => bare([key.senderPn, key.remoteJidAlt, key.participantPn, key.remoteJid].find((j) => String(j || "").endsWith("@s.whatsapp.net")) || key.remoteJid);

const MAX_AUDIO = 5_000_000; // bytes; a voice note is ~10 kB a second, so this is minutes of speech

async function forward(msg) {
  const text = msg.message?.conversation || msg.message?.extendedTextMessage?.text;
  const voice = msg.message?.audioMessage; // a voice note (or an audio file) the owner sent back
  if (!text && !voice) return;
  const from = msg.key.fromMe ? bare(sock.user?.id) : phoneOf(msg.key);
  const body = { from, id: msg.key.id };
  if (text) body.text = text;
  else {
    try {
      const buf = await downloadMediaMessage(msg, "buffer", {}, { logger, reuploadRequest: sock.updateMediaMessage });
      if (buf.length > MAX_AUDIO) return console.log(`voice note from +${from.slice(0, 2)}...${from.slice(-3)} too long, skipped`);
      body.audio = { data: buf.toString("base64"), mime: voice.mimetype || "audio/ogg" };
    } catch (e) {
      return console.log(`could not download a voice note: ${e.message}`);
    }
  }
  try {
    const r = await fetch(`${DHADKAN_URL}/webhooks/waweb`, {
      method: "POST",
      headers: { "Content-Type": "application/json", ...(TOKEN ? { Authorization: `Bearer ${TOKEN}` } : {}) },
      body: JSON.stringify(body),
    });
    console.log(`${text ? "reply" : "voice note"} from +${from.slice(0, 2)}...${from.slice(-3)} -> Dhadkan (${r.status})`);
  } catch (e) {
    console.log(`could not reach Dhadkan at ${DHADKAN_URL}: ${e.message}`);
  }
}

// Baileys logs every old synced message it can't decrypt ("failed to decrypt message", PreKeyError) and
// newsletter notices it doesn't parse. Both are harmless for sending alerts, so they are left out.
const NOISE = ["failed to decrypt message", "Invalid mex newsletter notification"];
const logger = pino({
  level: "warn",
  hooks: {
    logMethod(args, method) {
      const msg = args.find((a) => typeof a === "string");
      if (msg && NOISE.some((n) => msg.includes(n))) return;
      return method.apply(this, args);
    },
  },
});

async function connect() {
  const { state, saveCreds } = await useMultiFileAuthState(AUTH_DIR);
  const { version } = await fetchLatestBaileysVersion().catch(() => ({ version: undefined }));
  sock = makeWASocket({ auth: state, version, logger, browser: ["Dhadkan", "Chrome", "1.0"],
    getMessage: async (key) => sentMsgs.get(key.id),
    markOnlineOnConnect: false, syncFullHistory: false,
    shouldSyncHistoryMessage: () => false });  // old chats are never needed; syncing them can use 100s of MB
  sock.ev.on("creds.update", saveCreds);
  sock.ev.on("messages.upsert", ({ messages, type }) => {
    if (type !== "notify") return;
    for (const msg of messages) {
      const jidFrom = msg.key.remoteJid || "";
      if (!jidFrom.endsWith("@s.whatsapp.net") && !jidFrom.endsWith("@lid")) continue; // no groups, no status
      const selfChat = bare(jidFrom) === bare(sock.user?.id) || bare(jidFrom) === bare(sock.user?.lid);
      if (!msg.key.fromMe) {
        if (ALLOWED.has(phoneOf(msg.key))) void forward(msg); // anyone else: ignored, never sent to Dhadkan
      }
      // in "Message yourself", wait a moment so our own just-sent alert is recognised and skipped
      else if (selfChat) setTimeout(() => sentIds.has(msg.key.id) || void forward(msg), 1500);
    }
  });
  sock.ev.on("connection.update", ({ connection, lastDisconnect, qr }) => {
    if (qr) {
      lastQr = qr;
      console.log("\nScan this with WhatsApp on your phone: Settings > Linked devices > Link a device\n");
      qrcode.generate(qr, { small: true });
    }
    if (connection === "open") {
      ready = true;
      lastQr = null;
      console.log(`WhatsApp linked as +${sock.user?.id?.split(":")[0]?.split("@")[0]}. Dhadkan can send now.`);
    }
    if (connection === "close") {
      ready = false;
      const code = lastDisconnect?.error?.output?.statusCode;
      if (code === DisconnectReason.loggedOut) {
        if (storeOn()) {  // a server: drop the dead login everywhere and show a fresh QR (/whatsapp/link)
          console.log("Logged out from the phone. Showing a new QR to link again.");
          fs.rmSync(AUTH_DIR, { recursive: true, force: true });
          void forget().finally(() => setTimeout(connect, 3000));
          return;
        }
        console.log("Logged out from the phone. Delete tools/wa-web/auth and run npm start again to relink.");
        return;
      }
      console.log(`Connection closed (${code ?? "unknown"}); reconnecting in 3 s`);
      setTimeout(connect, 3000);
    }
  });
}

const jid = (to) => {
  const digits = String(to).replace(/\D/g, "");
  if (digits.length < 10) throw Object.assign(new Error(`not a phone number: ${to}`), { status: 400 });
  return `${digits}@s.whatsapp.net`;
};
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));

let chain = Promise.resolve(); // one message at a time, spaced out
function send(body) {
  const run = async () => {
    const now = Date.now();
    while (sentAt.length && now - sentAt[0] > 3600_000) sentAt.shift();
    if (sentAt.length >= CAP) throw Object.assign(new Error(`hourly cap of ${CAP} reached`), { status: 429 });
    const wait = lastSend + GAP_MS - now;
    if (wait > 0) await sleep(wait);
    const to = jid(body.to);
    ALLOWED.add(bare(to)); // their reply ("1" / "2" / "3") may come back to Dhadkan
    const ids = [];
    if (body.text) ids.push(remember(await sock.sendMessage(to, { text: String(body.text).slice(0, 4000) })));
    for (const m of body.media || []) {
      if (!m.path || !fs.existsSync(m.path)) continue; // a missing file never blocks the text
      const msg = m.mime?.startsWith("audio/")
        ? { audio: { url: m.path }, mimetype: "audio/ogg; codecs=opus", ptt: true }
        : { image: { url: m.path }, caption: m.caption || "" };
      ids.push(remember(await sock.sendMessage(to, msg)));
    }
    lastSend = Date.now();
    sentAt.push(lastSend);
    return ids;
  };
  const p = chain.then(run, run);
  chain = p.catch(() => {});
  return p;
}

const reply = (res, status, obj) => {
  res.writeHead(status, { "Content-Type": "application/json" });
  res.end(JSON.stringify(obj));
};

http
  .createServer((req, res) => {
    if (TOKEN && req.headers.authorization !== `Bearer ${TOKEN}`) return reply(res, 401, { error: "bad token" });
    if (req.method === "GET" && req.url === "/status") {
      return reply(res, 200, { ready, me: sock?.user?.id?.split(":")[0]?.split("@")[0] ?? null });
    }
    if (req.method === "GET" && req.url === "/qr") return reply(res, 200, { ready, qr: ready ? null : lastQr });
    if (req.method !== "POST" || req.url !== "/send") return reply(res, 404, { error: "not found" });
    let raw = "";
    req.on("data", (c) => (raw += c));
    req.on("end", async () => {
      if (!ready) return reply(res, 503, { error: "WhatsApp not linked yet: scan the QR in this terminal" });
      try {
        const ids = await send(JSON.parse(raw || "{}"));
        reply(res, 200, { ok: true, ids });
      } catch (e) {
        reply(res, e.status || 502, { error: String(e.message || e) });
      }
    });
  })
  .listen(PORT, "127.0.0.1", () => console.log(`Dhadkan WhatsApp link on http://127.0.0.1:${PORT}`));

// A dropped connection can make the WhatsApp library throw outside any send (e.g. a retry request on a closed
// socket during reconnect). Log it and keep running; the connection.update handler reconnects.
let lastCrash = 0;
const survive = (kind) => (err) => {
  console.log(`${kind}: ${err?.message || err} (still running)`);
  if (!ready && Date.now() - lastCrash > 30_000) {
    lastCrash = Date.now();
    setTimeout(() => (ready ? null : connect().catch((e) => console.log(`reconnect failed: ${e.message}`))), 5000);
  }
};
process.on("unhandledRejection", survive("unhandled rejection"));
process.on("uncaughtException", survive("uncaught error"));

await restore(AUTH_DIR); // a server that forgot its files: the saved login, no QR (store.mjs)
keepSaving(AUTH_DIR);
connect();
