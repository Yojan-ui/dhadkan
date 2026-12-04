// ?view=phones: the owner's and the mechanic's WhatsApp side by side, for a demo without phones. Framed like
// the Digital Twin (same backdrop, title and nav); the phones themselves keep WhatsApp's own colours.
import { useLive, useMeta } from "../api";
import { TwinNav } from "../iso/Nav";
import { WaPhones } from "../ui/WaPhones";
import "./phones.css";

export function PhonesScreen() {
  useLive(); // opens the live connection, which is what loads the factories (meta)
  const meta = useMeta();
  return (
    <main className="wa-twin">
      <header className="wa-twin-head">
        <div>
          <h1>Dhadkan · WhatsApp</h1>
          <p>
            Both sides of the conversation: what the owner gets, what the mechanic gets, and what they reply.
          </p>
        </div>
        <TwinNav here="phones" />
      </header>
      <section className="wa-screen">
        {meta ? <WaPhones factories={meta.factories} /> : <p className="dim">connecting…</p>}
      </section>
      <p className="demo-tag">Demo data: simulated factories replaying real recordings (DCASE, NASA IMS)</p>
    </main>
  );
}
