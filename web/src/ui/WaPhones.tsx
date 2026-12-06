// The owner's and the mechanic's WhatsApp side by side (?view=phones, and at the foot of the phone list).
// A pane on a real number mirrors the real chat: what Dhadkan sent and what the person replied from their phone,
// read only here. A pane on a demo number (dry run, or +0 with DHADKAN_DEMO_MECHANIC=1) is played on screen:
// replies go to /api/wa/simulate, the same code path as the webhook, and nothing leaves the laptop.
import { useCallback, useEffect, useRef, useState, type ReactNode } from "react";
import { get, post } from "../api";

interface Msg {
  ts: number;
  dir: "in" | "out";
  text: string | null;
  kind: string;
  status?: string;
  media?: boolean;
  simulated?: boolean;
}
type Mode = "real" | "demo" | "none";
interface Phones {
  owner: string | null;
  mechanic: string | null;
  technician: string | null;
  provider: string;
  owner_mode?: Mode;
  mechanic_mode?: Mode;
  same_number?: boolean;
  link_up?: boolean | null;
  owner_thread: Msg[];
  mechanic_thread: Msg[];
}
type Role = "owner" | "mechanic";

const EMPTY: Record<Role, Record<"real" | "demo", string>> = {
  owner: {
    real: "Nothing yet. Start Demo mode on the Digital Twin with this number: the alert and every reply show up here.",
    demo: "Nothing yet. Start Demo mode on the Digital Twin, or tap a reply below.",
  },
  mechanic: {
    real: "Nothing yet. The job arrives here once the owner replies 1 to an alert.",
    demo: "Nothing yet. The job arrives here once the owner replies 1; then answer it below.",
  },
};

const QUICK: Record<Role, string[]> = {
  owner: ["1", "2", "status", "kitna kharcha", "kab aayega mistri", "band karo"],
  mechanic: ["1", "2", "3", "raste mein 20 min", "ho gaya: bearing badla"],
};

function toB64(file: File): Promise<string> {
  return new Promise((resolve, reject) => {
    const r = new FileReader();
    r.onload = () => resolve(String(r.result).split(",", 2)[1] ?? "");
    r.onerror = () => reject(r.error);
    r.readAsDataURL(file);
  });
}

function Phone({
  role,
  title,
  number,
  mode,
  thread,
  factory,
  onSent,
}: {
  role: Role;
  title: string;
  number: string | null;
  mode: "real" | "demo";
  thread: Msg[];
  factory: string;
  onSent: () => void;
}) {
  const end = useRef<HTMLLIElement>(null);
  useEffect(() => end.current?.scrollIntoView({ block: "end" }), [thread.length]);
  const [text, setText] = useState("");
  const [err, setErr] = useState<string | null>(null);
  const send = async (body: Record<string, unknown>) => {
    setErr(null);
    try {
      await post("/api/wa/simulate", { role, factory, ...body });
      onSent();
    } catch (e) {
      setErr(String((e as Error).message));
    }
  };
  const file = async (f: File | undefined, kind: "image" | "audio") => {
    if (!f) return;
    const b64 = await toB64(f);
    await send(
      kind === "image"
        ? { image_b64: b64, mime: f.type, text: text || null }
        : { audio_b64: b64, mime: f.type },
    );
    setText("");
  };
  return (
    <section className="wa-phone" aria-label={`${title} phone`}>
      <header className="wa-head">
        <span>
          <b>{title}</b>
          <span className={`wa-badge ${mode}`}>{mode === "real" ? "real WhatsApp" : "demo phone"}</span>
        </span>
        <span className="mono tiny">{number?.replace(/^whatsapp:/, "")}</span>
      </header>
      <ol className="wa-thread">
        {thread.length === 0 && <li className="wa-empty">{EMPTY[role][mode]}</li>}
        {thread.map((m, i) => (
          // on this phone, Dhadkan's messages arrive (left); the person's own replies go out (right)
          <li key={i} className={m.dir === "out" ? "wa-recv" : "wa-sent"}>
            {m.media && <span className="wa-media">{m.kind === "image" ? "📷 photo" : "🎤 recording"}</span>}
            {m.text && <span>{m.text}</span>}
            <small>
              {new Date(m.ts * 1000).toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" })}
              {m.dir === "out" && m.status ? ` · ${m.status.replace("_", " ")}` : ""}
            </small>
          </li>
        ))}
        <li ref={end} className="wa-end" aria-hidden />
      </ol>
      {mode === "real" ? (
        <p className="wa-readonly">Replies come from the phone and appear here within a second.</p>
      ) : (
        <>
          <div className="wa-quick">
            {QUICK[role].map((q) => (
              <button key={q} onClick={() => void send({ text: q })} disabled={!number}>
                {q}
              </button>
            ))}
          </div>
          <form
            className="wa-input"
            onSubmit={(e) => {
              e.preventDefault();
              if (text.trim()) void send({ text: text.trim() }).then(() => setText(""));
            }}
          >
            <input
              value={text}
              onChange={(e) => setText(e.target.value)}
              placeholder="Message"
              disabled={!number}
            />
            <label className="wa-file" title="send a photo">
              📷
              <input
                type="file"
                accept="image/*"
                hidden
                onChange={(e) => void file(e.target.files?.[0], "image")}
              />
            </label>
            {role === "owner" && (
              <label className="wa-file" title="send a recording">
                🎤
                <input
                  type="file"
                  accept="audio/*"
                  hidden
                  onChange={(e) => void file(e.target.files?.[0], "audio")}
                />
              </label>
            )}
            <button type="submit" disabled={!number || !text.trim()}>
              Send
            </button>
          </form>
        </>
      )}
      {err && <p className="wa-err">{err}</p>}
    </section>
  );
}

function modeOf(p: Phones | null, role: Role): "real" | "demo" | "none" {
  if (!p) return "none";
  const m = p[`${role}_mode`];
  if (m) return m;
  if (!p[role]) return "none"; // an older server without the modes
  return p.provider === "dry_run" || p[role]?.startsWith("+0") ? "demo" : "real";
}

function status(p: Phones | null): string {
  if (!p) return "";
  if (p.provider === "dry_run") return "Dry run: nothing leaves this laptop";
  if (p.link_up === false) return "WhatsApp link is down: start it with make wa-web";
  if (p.link_up) return "WhatsApp linked · live";
  return `WhatsApp via ${p.provider}`;
}

function Setup({ title, children }: { title: string; children: ReactNode }) {
  return (
    <section className="wa-phone wa-setup" aria-label={`${title}: setup`}>
      <header className="wa-head">
        <b>{title}</b>
      </header>
      <p>{children}</p>
    </section>
  );
}

export function WaPhones({ factories }: { factories: { id: string; name: string }[] }) {
  const [factory, setFactory] = useState(factories[0]?.id ?? "A");
  const [p, setP] = useState<Phones | null>(null);
  const [err, setErr] = useState<string | null>(null);
  const load = useCallback(async () => {
    try {
      setP(await get<Phones>(`/api/wa/phones?factory=${encodeURIComponent(factory)}`));
      setErr(null);
    } catch (e) {
      setErr(String((e as Error).message));
    }
  }, [factory]);
  useEffect(() => {
    void load();
    const id = setInterval(() => void load(), 2000);
    return () => clearInterval(id);
  }, [load]);
  const ownerMode = modeOf(p, "owner");
  const mechMode = modeOf(p, "mechanic");
  const mechTitle = `Mechanic${p?.technician ? ` · ${p.technician}` : ""}`;
  return (
    <div className="wa-phones">
      <div className="row between wa-bar">
        <label>
          Factory{" "}
          <select value={factory} onChange={(e) => setFactory(e.target.value)}>
            {factories.map((f) => (
              <option key={f.id} value={f.id}>
                {f.id} {f.name}
              </option>
            ))}
          </select>
        </label>
        <span className="tiny muted">{status(p)}</span>
      </div>
      {err && <p className="wa-err">{err}</p>}
      {!p ? null : (
        <div className="wa-pair">
          {ownerMode === "none" ? (
            <Setup title="Owner">
              No owner number yet. Start <a href="/">Demo mode</a> on the Digital Twin with a +91 number, or
              set DHADKAN_PHONE_{factory} in .env.
            </Setup>
          ) : (
            <Phone
              role="owner"
              title={p?.same_number ? "Owner · also the mechanic" : "Owner"}
              number={p?.owner ?? null}
              mode={ownerMode}
              thread={p?.owner_thread ?? []}
              factory={factory}
              onSent={load}
            />
          )}
          {p?.same_number && mechMode === "real" ? (
            <Setup title={mechTitle}>
              The mechanic is on the owner's own number, so this side would only repeat the chat on the left.
              To play the mechanic here instead: in .env set DHADKAN_DEMO_MECHANIC=1, leave DHADKAN_MECHANIC_
              {factory} empty, and restart.
            </Setup>
          ) : mechMode === "none" ? (
            <Setup title={mechTitle}>
              No mechanic number. For a mechanic played on this screen, set DHADKAN_DEMO_MECHANIC=1 in .env
              and restart.
            </Setup>
          ) : (
            <Phone
              role="mechanic"
              title={mechTitle}
              number={p?.mechanic ?? null}
              mode={mechMode}
              thread={p?.mechanic_thread ?? []}
              factory={factory}
              onSent={load}
            />
          )}
        </div>
      )}
    </div>
  );
}
