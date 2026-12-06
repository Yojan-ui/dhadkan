// The add-on modules, and what the owner has allowed (server/modules). ?view=modules&f=A&lang=hi
import { useCallback, useEffect, useState } from "react";
import { get, post } from "../api";
import { ASK_CODE, inLang, type Lang } from "../langs";

type Words = Partial<Record<Lang, string>>;
type Mod = {
  name: string;
  title: Words;
  status: "on" | "off" | "failed";
  label: string | null;
  why?: string;
};
type Grant = { ref: string; title: string; granted: number; expires: number };

const day = (s: number) => new Date(s * 1000).toLocaleDateString("en-GB");

export function ModulesScreen({ factory, lang }: { factory: string; lang: Lang }) {
  const [mods, setMods] = useState<Mod[]>([]);
  const [text, setText] = useState<Record<string, Words>>({});
  const [grants, setGrants] = useState<Grant[] | null>(null);
  const [err, setErr] = useState<string | null>(null);
  const t = (k: string) => text[k]?.[lang] ?? "";
  const load = useCallback(() => {
    get<{ modules: Mod[]; text: Record<string, Words> }>("/api/modules")
      .then((r) => (setMods(r.modules), setText(r.text)))
      .catch((e: Error) => setErr(e.message));
    get<{ grants: Grant[] }>(`/api/modules/consent/${encodeURIComponent(factory)}`)
      .then((r) => setGrants(r.grants))
      .catch(() => setErr(inLang(ASK_CODE, lang)));
  }, [factory, lang]);
  useEffect(load, [load]);
  const end = (ref: string) =>
    post(`/api/modules/consent/${encodeURIComponent(factory)}/${ref}/revoke`)
      .then(load)
      .catch((e: Error) => setErr(e.message));
  return (
    <main className="lite" lang={lang === "hi_latn" ? "hi-Latn" : lang}>
      <header className="lite-head">
        <h1>{t("screen_permissions")}</h1>
      </header>
      {err && <p className="lite-line">{err}</p>}
      {grants?.length === 0 && <p className="lite-line">{t("screen_none")}</p>}
      {grants?.map((g) => (
        <section key={g.ref} className="lite-card">
          <div className="lite-row">
            <h2>{g.title}</h2>
            <span className="lite-tag">{g.ref}</span>
          </div>
          <p className="lite-line">
            {day(g.granted)} – {day(g.expires)}
          </p>
          <button className="lite-btn" onClick={() => void end(g.ref)}>
            {t("screen_end")}
          </button>
        </section>
      ))}
      <h2 className="lite-h2">{t("screen_modules")}</h2>
      {mods.map((m) => (
        <section key={m.name} className="lite-card">
          <div className="lite-row">
            <h2>{m.title[lang] ?? m.title.en ?? m.name}</h2>
            <span className="lite-tag">
              {m.status === "on" ? "✓" : "✗"} {m.label}
            </span>
          </div>
        </section>
      ))}
    </main>
  );
}
