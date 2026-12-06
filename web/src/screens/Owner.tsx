// Owner screen (phone, white): one card per machine in the owner's language. Status, one line of advice,
// rupees at risk, and the decision buttons (the same path as a WhatsApp reply). ?view=owner&f=A&lang=hi
import { useEffect, useState } from "react";
import { get, post, useLive, useMeta, type DiagnosisCard, type Machine } from "../api";
import { ASK_CODE, inLang, langInfo, type Lang } from "../langs";

const L: Partial<Record<Lang, Record<string, string>>> = {
  hi: {
    suno: "सुनो",
    novoice: "आवाज़ अभी नहीं बन सकी",
    title: "मेरी मशीनें",
    ok: "ठीक",
    learning: "सीख रही है",
    risk: "खतरे में (2 दिन)",
    none: "सब ठीक है।",
    demo: "डेमो डेटा",
    sent: "भेज दिया",
    noreq: "अभी कोई अनुरोध नहीं",
  },
  hi_latn: {
    suno: "Suno",
    novoice: "Awaaz abhi nahi ban saki",
    title: "Meri machines",
    ok: "Theek",
    learning: "Seekh rahi hai",
    risk: "khatre mein (2 din)",
    none: "Sab theek hai.",
    demo: "demo data",
    sent: "Bhej diya",
    noreq: "Abhi koi request nahi",
  },
  mr: {
    suno: "ऐका",
    novoice: "आवाज आत्ता तयार झाला नाही",
    title: "माझ्या मशीन",
    ok: "ठीक",
    learning: "शिकत आहे",
    risk: "धोक्यात (2 दिवस)",
    none: "सगळे ठीक आहे.",
    demo: "डेमो डेटा",
    sent: "पाठवले",
    noreq: "आत्ता विनंती नाही",
  },
  gu: {
    suno: "સાંભળો",
    novoice: "અવાજ હમણાં બની શક્યો નહીં",
    title: "મારા મશીન",
    ok: "ઠીક",
    learning: "શીખે છે",
    risk: "જોખમમાં (2 દિવસ)",
    none: "બધું ઠીક છે.",
    demo: "ડેમો ડેટા",
    sent: "મોકલ્યું",
    noreq: "હમણાં કોઈ વિનંતી નથી",
  },
  ta: {
    suno: "கேளுங்கள்",
    novoice: "இப்போது குரல் இல்லை",
    title: "என் இயந்திரங்கள்",
    ok: "சரி",
    learning: "கற்றுக்கொள்கிறது",
    risk: "ஆபத்தில் (2 நாள்)",
    none: "எல்லாம் சரியாக உள்ளது.",
    demo: "டெமோ தரவு",
    sent: "அனுப்பப்பட்டது",
    noreq: "கோரிக்கை இல்லை",
  },
  te: {
    suno: "వినండి",
    novoice: "ఇప్పుడు వాయిస్ లేదు",
    title: "నా యంత్రాలు",
    ok: "బాగుంది",
    learning: "నేర్చుకుంటోంది",
    risk: "ప్రమాదంలో (2 రోజులు)",
    none: "అంతా బాగుంది.",
    demo: "డెమో డేటా",
    sent: "పంపాను",
    noreq: "అభ్యర్థన లేదు",
  },
  kn: {
    suno: "ಕೇಳಿ",
    novoice: "ಈಗ ಧ್ವನಿ ಇಲ್ಲ",
    title: "ನನ್ನ ಯಂತ್ರಗಳು",
    ok: "ಸರಿ",
    learning: "ಕಲಿಯುತ್ತಿದೆ",
    risk: "ಅಪಾಯದಲ್ಲಿ (2 ದಿನ)",
    none: "ಎಲ್ಲವೂ ಸರಿಯಾಗಿದೆ.",
    demo: "ಡೆಮೊ ಡೇಟಾ",
    sent: "ಕಳುಹಿಸಲಾಗಿದೆ",
    noreq: "ಯಾವುದೇ ವಿನಂತಿ ಇಲ್ಲ",
  },
  ml: {
    suno: "കേൾക്കൂ",
    novoice: "ഇപ്പോൾ ശബ്ദം ലഭ്യമല്ല",
    title: "എന്റെ മെഷീനുകൾ",
    ok: "ശരി",
    learning: "പഠിക്കുന്നു",
    risk: "അപകടത്തിൽ (2 ദിവസം)",
    none: "എല്ലാം ശരിയാണ്.",
    demo: "ഡെമോ ഡാറ്റ",
    sent: "അയച്ചു",
    noreq: "അഭ്യർത്ഥനയില്ല",
  },
  bn: {
    suno: "শুনুন",
    novoice: "এখন আওয়াজ তৈরি হলো না",
    title: "আমার মেশিন",
    ok: "ঠিক আছে",
    learning: "শিখছে",
    risk: "ঝুঁকিতে (2 দিন)",
    none: "সব ঠিক আছে।",
    demo: "ডেমো ডেটা",
    sent: "পাঠানো হয়েছে",
    noreq: "এখন কোনো অনুরোধ নেই",
  },
  pa: {
    suno: "ਸੁਣੋ",
    novoice: "ਆਵਾਜ਼ ਅਜੇ ਨਹੀਂ ਬਣ ਸਕੀ",
    title: "ਮੇਰੀਆਂ ਮਸ਼ੀਨਾਂ",
    ok: "ਠੀਕ",
    learning: "ਸਿੱਖ ਰਹੀ ਹੈ",
    risk: "ਖ਼ਤਰੇ ਵਿੱਚ (2 ਦਿਨ)",
    none: "ਸਭ ਠੀਕ ਹੈ।",
    demo: "ਡੈਮੋ ਡੇਟਾ",
    sent: "ਭੇਜ ਦਿੱਤਾ",
    noreq: "ਅਜੇ ਕੋਈ ਬੇਨਤੀ ਨਹੀਂ",
  },
  or: {
    suno: "ଶୁଣନ୍ତୁ",
    novoice: "ଏବେ ସ୍ୱର ତିଆରି ହୋଇପାରିଲା ନାହିଁ",
    title: "ମୋର ମେସିନ",
    ok: "ଠିକ",
    learning: "ଶିଖୁଛି",
    risk: "ବିପଦରେ (2 ଦିନ)",
    none: "ସବୁ ଠିକ ଅଛି।",
    demo: "ଡେମୋ ଡାଟା",
    sent: "ପଠାଗଲା",
    noreq: "ଏବେ କୌଣସି ଅନୁରୋଧ ନାହିଁ",
  },
  en: {
    suno: "Listen",
    novoice: "No voice right now",
    title: "My machines",
    ok: "Fine",
    learning: "Learning",
    risk: "at risk (2 days)",
    none: "Everything is fine.",
    demo: "demo data",
    sent: "Sent",
    noreq: "No open request",
  },
};
const BUTTONS: Partial<Record<Lang, [string, string, string, string]>> = {
  hi: ["मिस्त्री बुलाओ", "बाद में", "पूरी जानकारी", "क्लेम मदद"],
  hi_latn: ["Mechanic bulao", "Baad mein", "Details", "Claim madad"],
  mr: ["मिस्त्री बोलवा", "उद्या", "माहिती", "क्लेम मदत"],
  gu: ["મિસ્ત્રી બોલાવો", "કાલે", "માહિતી", "ક્લેમ મદદ"],
  ta: ["மெக்கானிக் அழை", "பிறகு", "முழு விவரம்", "க்ளெய்ம் உதவி"],
  te: ["మెకానిక్‌ని పిలవండి", "తర్వాత", "పూర్తి వివరాలు", "క్లెయిమ్ సహాయం"],
  kn: ["ಮೆಕ್ಯಾನಿಕ್ ಕರೆಯಿರಿ", "ನಂತರ", "ಪೂರ್ಣ ವಿವರ", "ಕ್ಲೈಮ್ ಸಹಾಯ"],
  ml: ["മെക്കാനിക്കിനെ വിളിക്കൂ", "പിന്നീട്", "മുഴുവൻ വിവരം", "ക്ലെയിം സഹായം"],
  bn: ["মিস্ত্রি ডাকুন", "পরে", "পুরো তথ্য", "ক্লেমে সাহায্য"],
  pa: ["ਮਿਸਤਰੀ ਬੁਲਾਓ", "ਬਾਅਦ ਵਿੱਚ", "ਪੂਰੀ ਜਾਣਕਾਰੀ", "ਕਲੇਮ ਮਦਦ"],
  or: ["ମିସ୍ତ୍ରୀ ଡାକନ୍ତୁ", "ପରେ", "ପୂରା ତଥ୍ୟ", "କ୍ଲେମ ସାହାଯ୍ୟ"],
  // the first three as on WhatsApp (server/regional_langs.yaml); drafts, not yet reviewed
  as: ["মিস্ত্ৰী মাতক", "পিছত", "সম্পূৰ্ণ তথ্য", "ক্লেইম সহায়"],
  brx: ["मिस्त्रिखौ लिंहो", "उनाव", "आबुं खौरां", "क्लेम हेफाजाब"],
  doi: ["मिस्त्री सद्दो", "बाद च", "पूरी जानकारी", "क्लेम मदद"],
  ks: ["مستری اَنِو", "پتہٕ", "پوٗرٕ تفصیل", "کلیم مدد"],
  kok: ["मेस्त्रीक आपयात", "मागीर", "पुराय म्हायती", "क्लेम आदार"],
  mai: ["मिस्त्री बजाउ", "बाद मे", "पूरा जानकारी", "क्लेम मदति"],
  mni: ["ꯃꯤꯁ꯭ꯇ꯭ꯔꯤ ꯀꯧꯔꯣ", "ꯃꯇꯨꯡꯗ", "ꯄꯥꯎ ꯃꯄꯨꯡ", "ꯀ꯭ꯂꯦꯝ ꯃꯇꯦꯡ"],
  ne: ["मिस्त्री बोलाऊ", "पछि", "पूरा जानकारी", "क्लेम सहयोग"],
  sa: ["शिल्पिनम् आह्वयतु", "पश्चात्", "पूर्णविवरणम्", "क्लेम साहाय्यम्"],
  sat: ["ᱢᱤᱥᱛᱨᱤ ᱦᱚᱦᱚ", "ᱛᱟᱭᱚᱢ", "ᱡᱚᱛᱚ ᱠᱷᱚᱵᱚᱨ", "ᱠᱞᱮᱢ ᱜᱚᱲᱚ"],
  sd: ["مستري گهرايو", "پوءِ", "پوري ڄاڻ", "ڪليم مدد"],
  ur: ["مستری بلائیں", "بعد میں", "پوری تفصیل", "کلیم میں مدد"],
  bho: ["मिस्त्री बोलाईं", "बाद में", "पूरा जानकारी", "क्लेम मदद"],
  raj: ["मिस्त्री बुलावो", "पछै", "पूरी जाणकारी", "क्लेम मदद"],
  hne: ["मिस्त्री बलाव", "पाछू", "पूरा जानकारी", "क्लेम मदद"],
  bgc: ["मिस्त्री बुलाओ", "पाच्छै", "पूरी जानकारी", "क्लेम मदद"],
  tcy: ["ಮೆಸ್ತ್ರಿನ್ ಲೆಪ್ಪುಲೆ", "ಬೊಕ್ಕ", "ಪೂರ ಮಾಹಿತಿ", "ಕ್ಲೇಮ್ ಸಹಾಯ"],
  kha: ["Khot u mistiri", "Hadien", "Baroh ki jingtip", "Jingiarap claim"],
  lus: ["Mistiri ko rawh", "Nakinah", "A kimchang", "Claim tanpuina"],
  en: ["Send mechanic", "Later", "Details", "Claim help"],
};
const rs = (v: number) => "₹" + Math.round(v).toLocaleString("en-IN");

export function OwnerScreen({ factory, lang }: { factory: string; lang: Lang }) {
  const state = useLive();
  const meta = useMeta();
  const f = meta?.factories.find((x) => x.id === factory);
  const t = inLang(L, lang);
  if (!state || !meta) return <main className="lite">…</main>;
  const mine = state.machines
    .filter((m) => m.factory === factory)
    .sort((a, b) => b.rupees_at_risk - a.rupees_at_risk || (b.risk3 ?? 0) - (a.risk3 ?? 0));
  const flagged = mine.filter((m) => ["alarm", "early_match", "watch"].includes(m.status));
  return (
    <main className="lite" lang={lang === "hi_latn" ? "hi-Latn" : lang} dir={langInfo(lang).dir}>
      <header className="lite-head">
        <h1>{t.title}</h1>
        <p className="lite-sub">
          {f?.name} · <span className="lite-tag">{t.demo}</span>
        </p>
      </header>
      {flagged.length === 0 && <p className="lite-line">{t.none}</p>}
      {flagged.map((m) => (
        <OwnerCard key={m.id} m={m} lang={lang} tick={state.tick} />
      ))}
      <ul className="lite-quiet">
        {mine
          .filter((m) => !flagged.includes(m))
          .map((m) => (
            <li key={m.id}>
              <b>{lang === "hi" || lang === "mr" ? m.name_local : m.name}</b>{" "}
              {m.status === "learning" && m.learning
                ? `${t.learning} ${m.learning.day}/${m.learning.of}`
                : t.ok}
            </li>
          ))}
      </ul>
    </main>
  );
}

const ORDER = ["watch", "repair_soon", "stop_now", "replace"];
type Alerted = { level: string; label: string };

function OwnerCard({ m, lang, tick }: { m: Machine; lang: Lang; tick: number }) {
  const t = inLang(L, lang);
  const [card, setCard] = useState<DiagnosisCard | null>(null);
  const [alerted, setAlerted] = useState<Alerted | null>(null);
  const [out, setOut] = useState<string | null>(null);
  useEffect(() => {
    let on = true;
    get<{ card: DiagnosisCard | null; alerted?: Alerted | null }>(`/api/diagnosis/${m.id}?lang=${lang}`)
      .then((r) => on && (setCard(r.card), setAlerted(r.alerted ?? null)))
      .catch(() => on && setCard(null));
    return () => {
      on = false;
    };
  }, [m.id, lang, tick]);
  const decide = async (choice: "book" | "later" | "details" | "claim") => {
    try {
      const r = await post<{ text?: string; booked?: boolean; why?: string }>("/api/owner/decide", {
        machine: m.id,
        choice,
        lang,
      });
      setOut(r.text ?? (r.why ? t.noreq : t.sent));
    } catch (e) {
      const status = (e as { status?: number }).status;
      if (status !== 401 && status !== 403) throw e;
      setOut(inLang(ASK_CODE, lang)); // not signed in: nothing was decided
    }
  };
  const [playing, setPlaying] = useState(false);
  // "suno": the alert read aloud, from the same template text (server/voice), in the owner's language
  const listen = async () => {
    setPlaying(true);
    try {
      const a = new Audio(`/api/voice/machine/${encodeURIComponent(m.id)}.ogg?lang=${lang}`);
      a.onended = () => setPlaying(false);
      a.onerror = () => {
        setPlaying(false);
        setOut(t.novoice);
      };
      await a.play();
    } catch {
      setPlaying(false);
      setOut(t.novoice);
    }
  };
  const what = card?.what?.[lang as "en"] ?? card?.unknown?.[lang as "en"];
  // the stage WhatsApp alerted at, if higher than this reading's: the owner sees the same label in both places
  const higher = alerted && card && ORDER.indexOf(alerted.level) > ORDER.indexOf(card.severity.level);
  const sev = higher ? alerted.label : card?.severity.label[lang as "en"];
  return (
    <section className="lite-card">
      <div className="lite-row">
        <h2>{lang === "hi" || lang === "mr" ? m.name_local : m.name}</h2>
        {sev && <span className="lite-sev">{sev}</span>}
        <button className="lite-suno" onClick={() => void listen()} disabled={playing} aria-label={t.suno}>
          🔊 {t.suno}
        </button>
      </div>
      {what && <p className="lite-line">{what}</p>}
      {m.rupees_at_risk > 0 && (
        <p className="lite-risk">
          {rs(m.rupees_at_risk)} {t.risk}
        </p>
      )}
      <div className="lite-btns">
        {inLang(BUTTONS, lang).map((b, i) => (
          <button
            key={b}
            className={i === 0 ? "lite-go" : "lite-btn"}
            onClick={() => decide((["book", "later", "details", "claim"] as const)[i])}
          >
            {b}
          </button>
        ))}
      </div>
      {out && <p className="lite-out">{out}</p>}
    </section>
  );
}
