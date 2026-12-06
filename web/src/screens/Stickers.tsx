// One QR sticker per machine (/record/stickers): print, cut, stick on the machine. Scanning opens /record for that
// machine with its token in the URL fragment (server/phone.py). Prints black on white.
import { useEffect, useState } from "react";
import { get } from "../api";
import "./phone.css";

interface Sticker {
  id: string;
  name: string;
  name_local?: string | null;
  factory: string;
  type: string;
  url: string;
  qr_svg: string; // made by the server (segno) from the URL alone
}

export function StickersScreen() {
  const [data, setData] = useState<{ base: string; public: boolean; stickers: Sticker[] } | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [factory, setFactory] = useState("all");
  useEffect(() => {
    get<{ base: string; public: boolean; stickers: Sticker[] }>("/api/phone/stickers")
      .then(setData)
      .catch((e) => setError(String((e as Error).message)));
  }, []);
  const factories = [...new Set((data?.stickers ?? []).map((s) => s.factory))];
  const shown = (data?.stickers ?? []).filter((s) => factory === "all" || s.factory === factory);
  const httpsOk = data?.base.startsWith("https://");
  return (
    <main className="ph ph-wide">
      <header className="ph-top no-print">
        <b>Machine stickers</b>
        <select value={factory} onChange={(e) => setFactory(e.target.value)}>
          <option value="all">All factories</option>
          {factories.map((f) => (
            <option key={f}>{f}</option>
          ))}
        </select>
        <button className="ph-lang" onClick={() => window.print()}>
          Print
        </button>
      </header>
      {error && <p className="ph-warn">{error}</p>}
      {data && !httpsOk && (
        <p className="ph-warn no-print">
          These codes point to {data.base}. A phone needs HTTPS for the microphone: start .\dev.ps1 tunnel and
          open this page through its https link (or set PUBLIC_BASE_URL), then print.
        </p>
      )}
      <p className="ph-muted no-print">
        Anyone who scans a sticker can send checks for that machine. Print only for your own machines.
      </p>
      <div className="ph-stickers">
        {shown.map((s) => (
          <figure key={s.id} className="ph-sticker">
            <div className="qr" dangerouslySetInnerHTML={{ __html: s.qr_svg }} />
            <figcaption>
              <b>{s.name_local || s.name}</b>
              <span>
                {s.id} · {s.type}
              </span>
              <span>Scan · phone on the motor · 10 s</span>
              <span lang="hi">स्कैन करें · फ़ोन मोटर पर · 10 सेकंड</span>
            </figcaption>
          </figure>
        ))}
      </div>
    </main>
  );
}
