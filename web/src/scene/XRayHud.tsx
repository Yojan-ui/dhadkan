// The DOM half of the X-ray view: a callout pinned to the part the diagnosis blames (text from
// /api/diagnosis/{mid}), and a floating panel with the live strip and the repair-loop tracker.
import { useEffect, useState } from "react";
import * as THREE from "three";
import { get, type Alert, type DiagnosisCard, type Machine, type Message } from "../api";
import { LiveStrip } from "../ui/LiveStrip";
import { RepairLoop } from "../ui/RepairLoop";
import { Label } from "./labels";
import type { Zone } from "./layout";
import { zoneAnchor, zoneWords } from "./XRay";

export function useCard(id: string, tick: number) {
  const [card, setCard] = useState<DiagnosisCard | null>(null);
  useEffect(() => {
    if (!id) {
      setCard(null);
      return;
    }
    let on = true;
    get<{ card: DiagnosisCard | null }>(`/api/diagnosis/${id}?lang=en`)
      .then((r) => on && setCard(r.card))
      .catch(() => on && setCard(null));
    return () => {
      on = false;
    };
  }, [id, tick]);
  return card;
}

const BY: Record<string, string> = { classifier: "CWRU classifier", owner: "owner's word" };

export function XRayCallout({
  m,
  base,
  zone,
  card,
}: {
  m: Machine;
  base: THREE.Vector3;
  zone: Zone | null;
  card: DiagnosisCard | null;
}) {
  if (!card?.fault || !card.name) return null;
  const at = zoneAnchor(m.shape, zone)
    .add(base)
    .add(new THREE.Vector3(0, 0.12, 0));
  const where = zoneWords(zone, m.shape);
  const by = card.named_by ? (BY[card.named_by] ?? card.named_by) : null;
  return (
    <Label at={at}>
      <div className="callout">
        <span className="callout-dot" aria-hidden />
        <div className="callout-text">
          {where && <b>{where}: </b>}
          {card.name.en}
          {by && <span className="muted"> ({by})</span>}
          {card.fix?.part && <div className="small muted">part: {card.fix.part.en}</div>}
        </div>
      </div>
    </Label>
  );
}

export function XRayHud({
  m,
  card,
  alerts,
  messages,
  tick,
  onBack,
}: {
  m: Machine;
  card: DiagnosisCard | null;
  alerts: Alert[];
  messages: Message[];
  tick: number;
  onBack: () => void;
}) {
  return (
    <aside className="xray-hud" aria-label={`inside ${m.name}`}>
      <div className="row between">
        <b>Inside {m.name}</b>
        <button className="btn ghost" onClick={onBack} title="Esc">
          Back to floor
        </button>
      </div>
      <p className="small muted">
        Casing shown as a ghost: shaft, bearings and rotor turn at the assumed nameplate speed while it runs.{" "}
        {card?.fault
          ? "The part the diagnosis blames glows orange."
          : "No fault named yet, so nothing is marked."}
      </p>
      <LiveStrip m={m} />
      <b className="small">Repair loop</b>
      <RepairLoop m={m} alerts={alerts} messages={messages} tick={tick} />
    </aside>
  );
}
