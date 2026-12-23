// "Guide": how to use the whole screen, one area at a time. It opens by itself on the first visit and from
// the Guide button any time after. Each step lights up one part of the screen (everything else dims) and says
// in two plain sentences what it is and what to do with it. English or Hindi. No animation: steady boxes.
// It never changes anything on the server; the machine-panel step only selects a machine, like a click would.
import { useCallback, useEffect, useLayoutEffect, useRef, useState } from "react";

export type GuideLang = "en" | "hi";
const SEEN_KEY = "dhadkan.guide.seen.v1";
const LANG_KEY = "dhadkan.guide.lang";

interface Step {
  /** CSS selector of the area to light up; none = a card in the middle */
  at?: string;
  /** a different area on phones ("" = no area, card only) */
  phoneAt?: string;
  /** shown on laptops only / phones only */
  only?: "desk" | "phone";
  /** select the alerting machine first, so its panel is open */
  pick?: boolean;
  en: [string, string];
  hi: [string, string];
  /** other words on a phone, where there is no mouse, no Esc key and no QR code to scan */
  phoneText?: Record<GuideLang, string>;
}

const STEPS: Step[] = [
  {
    en: [
      "Welcome to Dhadkan",
      "Dhadkan listens to every machine and warns the owner on WhatsApp days before a breakdown. This guide shows each part of the screen in about a minute.",
    ],
    hi: [
      "धड़कन में आपका स्वागत है",
      "धड़कन हर मशीन की आवाज़ सुनता है और खराबी से कुछ दिन पहले मालिक को WhatsApp पर बताता है। यह गाइड एक मिनट में स्क्रीन का हर हिस्सा दिखाती है।",
    ],
  },
  {
    at: ".top .kpis",
    en: [
      "The top bar: the whole factory at a glance",
      "How many machines are normal, on watch (getting worse) and on alert (fix soon), the rupees at risk in the next 2 days, and where the mechanic goes next.",
    ],
    hi: [
      "ऊपर की पट्टी: पूरी फैक्ट्री एक नज़र में",
      "कितनी मशीनें ठीक हैं, कितनी पर नज़र रखनी है, कितनी पर अलर्ट है, अगले 2 दिन में कितने रुपये का जोखिम है, और मैकेनिक अगली बार कहाँ जाएगा।",
    ],
    phoneText: {
      en: "How many machines are normal, on watch (getting worse) and on alert (fix soon). A new machine counts as learning until Dhadkan knows its normal sound.",
      hi: "कितनी मशीनें ठीक हैं, कितनी पर नज़र रखनी है (बिगड़ रही हैं) और कितनी पर अलर्ट है (जल्दी ठीक करें)। नई मशीन तब तक learning में रहती है जब तक धड़कन उसकी सामान्य आवाज़ न सीख ले।",
    },
  },
  {
    at: ".attention",
    phoneAt: ".stage",
    en: [
      "Needs attention",
      "Machines on alert come first, then the ones to watch, each with the reason in one line, days left and money at risk. Click one to fly to it. Healthy machines are folded under Normal.",
    ],
    hi: [
      "ध्यान चाहिए",
      "अलर्ट वाली मशीनें सबसे ऊपर हैं, फिर नज़र रखने वाली: कारण, बचे हुए दिन और जोखिम की रकम के साथ। किसी पर क्लिक करें तो 3D में वहीं पहुँच जाएँगे। ठीक चल रही मशीनें नीचे Normal में हैं।",
    ],
    phoneText: {
      en: "Machines on alert come first, then the ones to watch, each with the reason, days left and money at risk. Tap one to open it. Healthy machines are folded under Normal.",
      hi: "अलर्ट वाली मशीनें सबसे ऊपर हैं, फिर नज़र रखने वाली: कारण, बचे हुए दिन और जोखिम की रकम के साथ। किसी पर टैप करें तो वह खुलेगी। ठीक चल रही मशीनें नीचे Normal में हैं।",
    },
  },
  {
    at: ".phone-switch",
    only: "phone",
    en: ["List or 3D", "Switch between the simple list of machines and the 3D factory."],
    hi: ["सूची या 3D", "मशीनों की सीधी सूची और 3D फैक्ट्री के बीच बदलें।"],
  },
  {
    at: ".stage .scene",
    only: "desk",
    en: [
      "The 3D factory floor",
      "Three small factories. Drag to turn, scroll to zoom, right-drag to move. Click a machine to open it; double-click to look inside. The ring under each machine is its health: green normal, amber watch, orange alert.",
    ],
    hi: [
      "3D फैक्ट्री",
      "तीन छोटी फैक्ट्रियाँ। घुमाने के लिए खींचें, ज़ूम के लिए स्क्रॉल करें। मशीन पर क्लिक करें तो उसका पैनल खुलता है, डबल-क्लिक करें तो अंदर दिखता है। मशीन के नीचे का घेरा उसकी सेहत है: हरा ठीक, पीला नज़र, नारंगी अलर्ट।",
    ],
  },
  {
    at: ".scene-tools",
    only: "desk",
    en: [
      "Tools on the floor",
      "Connections shows what feeds what (power, air, water, product) and what one stop takes down with it. How it works is a short story of the whole system: sensor, model, WhatsApp, repair.",
    ],
    hi: [
      "फ्लोर के बटन",
      "Connections दिखाता है कौन सी मशीन किससे जुड़ी है और एक मशीन रुकने से क्या-क्या रुकेगा। How it works पूरे सिस्टम की छोटी कहानी है: सेंसर, मॉडल, WhatsApp, मरम्मत।",
    ],
  },
  {
    at: ".right .panel",
    phoneAt: ".stage",
    pick: true,
    en: [
      "One machine, in full",
      "The answer is on top: what is wrong in plain words, days left, money at risk. Below it, Now has the live sound and what changed, Repair the likely part and its cost, History the last 14 days. Esc or × closes it.",
    ],
    hi: [
      "एक मशीन की पूरी जानकारी",
      "सबसे ऊपर जवाब है: क्या खराबी है सीधे शब्दों में, कितने दिन बचे हैं, कितना जोखिम है। नीचे Now में लाइव आवाज़ और क्या बदला, Repair में पुर्ज़ा और खर्च, History में पिछले 14 दिन। Esc या × से बंद करें।",
    ],
    phoneText: {
      en: "The answer is on top: what is wrong in plain words, days left, money at risk. Below it, Now has the live sound, Repair the likely part and its cost, History the last 14 days. Tap × to go back to the list.",
      hi: "सबसे ऊपर जवाब है: क्या खराबी है सीधे शब्दों में, कितने दिन बचे हैं, कितना जोखिम है। नीचे Now में लाइव आवाज़, Repair में पुर्ज़ा और खर्च, History में पिछले 14 दिन। सूची पर लौटने के लिए × दबाएँ।",
    },
  },
  {
    at: "[data-guide=ask]",
    en: [
      "Ask: any question, in your words",
      "Type or speak, in any of 31 languages: why is Loom 4 red, can it run till Friday, what will it cost. Every answer shows where it came from. When Dhadkan does not know, it says so.",
    ],
    hi: [
      "Ask: अपने शब्दों में कुछ भी पूछें",
      "31 भाषाओं में से किसी में भी लिखें या बोलें: लूम 4 लाल क्यों है, शुक्रवार तक चलेगी क्या, खर्च कितना आएगा। हर जवाब के नीचे लिखा होता है कि वह कहाँ से आया। जो नहीं पता, उसके लिए धड़कन साफ़ मना करता है।",
    ],
  },
  {
    at: "[data-guide=demo]",
    en: [
      "Demo mode: see an alert reach WhatsApp",
      "Replays a real recorded bearing failure. Type any WhatsApp number and pick a language: the alert arrives on that phone. The mechanic's buttons (accept the job, on my way, fixed) are inside the same panel. The second tab, 14-day story, plays two weeks of readings and then a growing fault.",
    ],
    hi: [
      "Demo mode: WhatsApp पर अलर्ट देखें",
      "असली रिकॉर्ड की गई बेयरिंग खराबी फिर से चलाता है। कोई भी WhatsApp नंबर डालें और भाषा चुनें: अलर्ट उसी फ़ोन पर आएगा। मैकेनिक के बटन (काम लिया, रास्ते में, ठीक हो गया) भी इसी पैनल में हैं। दूसरा टैब, 14-day story, दो हफ़्ते की रीडिंग और फिर बढ़ती खराबी दिखाता है।",
    ],
  },
  {
    at: "[data-guide=phone]",
    en: [
      "Record with phone",
      "Check any machine with just a phone: scan the QR code, hold the phone on the machine for 10 seconds, and get a verdict. The first 3 recordings learn that machine's normal sound.",
    ],
    hi: [
      "फ़ोन से रिकॉर्ड करें",
      "सिर्फ़ फ़ोन से किसी भी मशीन की जाँच करें: QR कोड स्कैन करें, फ़ोन को 10 सेकंड मशीन पर रखें, और नतीजा पाएँ। पहली 3 रिकॉर्डिंग से मशीन की सामान्य आवाज़ सीखी जाती है।",
    ],
    phoneText: {
      en: "Check any machine with this phone: pick the machine, hold the phone on it for 10 seconds, and get a verdict. The first 3 recordings learn that machine's normal sound.",
      hi: "इसी फ़ोन से किसी भी मशीन की जाँच करें: मशीन चुनें, फ़ोन को 10 सेकंड मशीन पर रखें, और नतीजा पाएँ। पहली 3 रिकॉर्डिंग से मशीन की सामान्य आवाज़ सीखी जाती है।",
    },
  },
  {
    at: "[data-guide=system]",
    en: [
      "System: behind the screen",
      "Log: every decision the agent made and why. Scores: how well the models do on real recorded data. Operator: play a fault by hand. Help: colour key and shortcuts.",
    ],
    hi: [
      "System: स्क्रीन के पीछे",
      "Log: एजेंट का हर फ़ैसला और उसका कारण। Scores: असली रिकॉर्डिंग पर मॉडल कितने सही हैं। Operator: खुद खराबी चलाकर देखें। Help: रंगों का मतलब और शॉर्टकट।",
    ],
  },
  {
    at: "[data-guide=guide]",
    en: [
      "That's it",
      "Open this guide again any time with the Guide button. Nothing is booked or bought without the owner's reply on WhatsApp.",
    ],
    hi: [
      "बस इतना ही",
      "यह गाइड कभी भी Guide बटन से फिर खोलें। मालिक के WhatsApp जवाब के बिना कुछ भी बुक या खरीदा नहीं जाता।",
    ],
  },
];

const UI: Record<GuideLang, Record<string, string>> = {
  en: { next: "Next", back: "Back", skip: "Skip", done: "Done", keys: "Colour key and shortcuts" },
  hi: { next: "आगे", back: "पीछे", skip: "छोड़ें", done: "हो गया", keys: "रंगों का मतलब और शॉर्टकट" },
};

/** Opens by itself once per browser; `open` is then driven by the Guide button. */
export function useGuide(ready: boolean) {
  const [open, setOpen] = useState(false);
  useEffect(() => {
    if (!ready) return;
    try {
      if (!localStorage.getItem(SEEN_KEY)) setOpen(true);
    } catch {
      /* private mode: no first-visit guide */
    }
  }, [ready]);
  const close = useCallback(() => {
    setOpen(false);
    try {
      localStorage.setItem(SEEN_KEY, "1");
    } catch {
      /* ignore */
    }
  }, []);
  return { open, show: () => setOpen(true), close };
}

interface Box {
  x: number;
  y: number;
  w: number;
  h: number;
}

function findBox(sel: string | undefined): Box | null {
  if (!sel) return null;
  const el = document.querySelector(sel);
  if (!el) return null;
  const r = el.getBoundingClientRect();
  if (r.width < 4 || r.height < 4) return null;
  const pad = 6;
  const x = Math.max(4, r.left - pad),
    y = Math.max(4, r.top - pad);
  const w = Math.min(window.innerWidth - 4, r.right + pad) - x,
    h = Math.min(window.innerHeight - 4, r.bottom + pad) - y;
  return { x, y, w, h };
}

export function Guide({
  phone,
  onClose,
  onPick,
  onUnpick,
  onKeys,
}: {
  phone: boolean;
  onClose: () => void;
  /** select the machine that needs attention (for the machine-panel step) */
  onPick: () => void;
  /** put the view back if the guide selected a machine */
  onUnpick: () => void;
  onKeys: () => void;
}) {
  const steps = STEPS.filter((s) => !s.only || s.only === (phone ? "phone" : "desk"));
  const [i, setI] = useState(0);
  const [lang, setLang] = useState<GuideLang>(() => {
    try {
      return localStorage.getItem(LANG_KEY) === "hi" ? "hi" : "en";
    } catch {
      return "en";
    }
  });
  const picked = useRef(false);
  const step = steps[Math.min(i, steps.length - 1)];
  const sel = phone && step.phoneAt !== undefined ? step.phoneAt || undefined : step.at;
  const [box, setBox] = useState<Box | null>(null);
  const card = useRef<HTMLDivElement>(null);
  const [pos, setPos] = useState<{ left: number; top: number } | null>(null);
  const last = i >= steps.length - 1;

  // select a machine for the panel step; put the view back when the guide moves on or closes
  useEffect(() => {
    if (step.pick && !picked.current) {
      picked.current = true;
      onPick();
    } else if (!step.pick && picked.current) {
      picked.current = false;
      onUnpick();
    }
  }, [step, onPick, onUnpick]);

  const finish = useCallback(() => {
    if (picked.current) onUnpick();
    picked.current = false;
    onClose();
  }, [onClose, onUnpick]);

  // the area to light up: measured now, again once the panel has opened, and on resize
  useLayoutEffect(() => {
    const measure = () => setBox(findBox(sel));
    measure();
    const t = window.setTimeout(measure, 350); // the right panel slides open in 0.25 s
    window.addEventListener("resize", measure);
    return () => {
      window.clearTimeout(t);
      window.removeEventListener("resize", measure);
    };
  }, [sel, i]);

  // place the card next to the lit area (below, above, beside), inside the window; before the first paint
  useLayoutEffect(() => {
    const c = card.current;
    if (!c) return;
    const vw = window.innerWidth,
      vh = window.innerHeight,
      cw = c.offsetWidth,
      ch = c.offsetHeight,
      gap = 14;
    const clampX = (x: number) => Math.min(Math.max(12, x), vw - cw - 12);
    const clampY = (y: number) => Math.min(Math.max(12, y), vh - ch - 12);
    if (!box) return setPos({ left: (vw - cw) / 2, top: Math.max(12, (vh - ch) / 2) });
    if (phone) {
      // phones: the card sits at the bottom, or at the top when the lit area is low on the screen (a list or a panel
      // fills the screen and starts at its top)
      const low = box.h < vh / 2 && box.y + box.h / 2 > vh / 2;
      return setPos({ left: (vw - cw) / 2, top: low ? 12 : vh - ch - 12 });
    }
    if (box.y + box.h + gap + ch < vh) return setPos({ left: clampX(box.x), top: box.y + box.h + gap });
    if (box.y - gap - ch > 0) return setPos({ left: clampX(box.x), top: box.y - gap - ch });
    if (box.x + box.w + gap + cw < vw) return setPos({ left: box.x + box.w + gap, top: clampY(box.y) });
    if (box.x - gap - cw > 0) return setPos({ left: box.x - gap - cw, top: clampY(box.y) });
    setPos({ left: (vw - cw) / 2, top: clampY(box.y + box.h / 2 - ch / 2) });
  }, [box, phone, i, lang]);

  // keys belong to the guide while it is open: arrows step, Esc closes
  useEffect(() => {
    const on = (e: KeyboardEvent) => {
      if (e.key === "Escape") finish();
      else if (e.key === "ArrowRight" || e.key === "Enter") {
        if (last) finish();
        else setI((v) => v + 1);
      } else if (e.key === "ArrowLeft") setI((v) => Math.max(0, v - 1));
      else return;
      e.preventDefault();
      e.stopPropagation();
    };
    window.addEventListener("keydown", on, true);
    return () => window.removeEventListener("keydown", on, true);
  }, [last, finish]);

  const pickLang = (l: GuideLang) => {
    setLang(l);
    try {
      localStorage.setItem(LANG_KEY, l);
    } catch {
      /* ignore */
    }
  };
  const title = step[lang][0];
  const body = (phone && step.phoneText?.[lang]) || step[lang][1];
  const ui = UI[lang];

  return (
    <div className={`guide ${phone ? "guide-phone" : ""}`} role="dialog" aria-modal="true" aria-label={title}>
      {box ? (
        <div className="guide-hole" style={{ left: box.x, top: box.y, width: box.w, height: box.h }} />
      ) : (
        <div className="guide-dim" />
      )}
      <div
        ref={card}
        className="guide-card"
        lang={lang}
        style={pos ? { left: pos.left, top: pos.top } : { visibility: "hidden" }}
      >
        <div className="row between guide-head">
          <span className="mono small muted">
            {i + 1} / {steps.length}
          </span>
          <div className="guide-lang" role="group" aria-label="language">
            <button
              className={lang === "en" ? "on" : ""}
              aria-pressed={lang === "en"}
              onClick={() => pickLang("en")}
            >
              English
            </button>
            <button
              className={lang === "hi" ? "on" : ""}
              aria-pressed={lang === "hi"}
              onClick={() => pickLang("hi")}
            >
              हिन्दी
            </button>
          </div>
        </div>
        <h3>{title}</h3>
        <p>{body}</p>
        {last && (
          <button className="guide-link small" onClick={() => (finish(), onKeys())}>
            {ui.keys}
          </button>
        )}
        <div className="row between guide-foot">
          {last ? (
            <span />
          ) : (
            <button className="btn ghost" onClick={finish}>
              {ui.skip}
            </button>
          )}
          <div className="row gap">
            {i > 0 && (
              <button className="btn ghost" onClick={() => setI(i - 1)}>
                {ui.back}
              </button>
            )}
            <button className="btn yes" onClick={() => (last ? finish() : setI(i + 1))} autoFocus>
              {last ? ui.done : ui.next}
            </button>
          </div>
        </div>
      </div>
    </div>
  );
}
