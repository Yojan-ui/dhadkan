// Owner languages, the same list and order as server/diagnosis.LANGS (tests/test_regional_langs.py checks it).
// Everything after Gujarati comes from server/regional_langs.yaml: DRAFT translations, not yet reviewed by
// native speakers. A language without its own text on a screen shows its fallback's (inLang), ending in English.
export const LANG_LIST = [
  { code: "en", label: "English", native: "English", group: "main" },
  { code: "hi", label: "Hindi", native: "हिंदी", group: "main" },
  { code: "mr", label: "Marathi", native: "मराठी", group: "main" },
  { code: "hi_latn", label: "Hindi (Roman script)", native: "Hindi", group: "main", fallback: "hi" },
  { code: "gu", label: "Gujarati", native: "ગુજરાતી", group: "main" },
  { code: "ta", label: "Tamil", native: "தமிழ்", group: "official", fallback: "en" },
  { code: "te", label: "Telugu", native: "తెలుగు", group: "official", fallback: "en" },
  { code: "kn", label: "Kannada", native: "ಕನ್ನಡ", group: "official", fallback: "en" },
  { code: "ml", label: "Malayalam", native: "മലയാളം", group: "official", fallback: "en" },
  { code: "bn", label: "Bengali", native: "বাংলা", group: "official", fallback: "en" },
  { code: "pa", label: "Punjabi", native: "ਪੰਜਾਬੀ", group: "official", fallback: "en" },
  { code: "or", label: "Odia", native: "ଓଡ଼ିଆ", group: "official", fallback: "en" },
  { code: "as", label: "Assamese", native: "অসমীয়া", group: "official", fallback: "bn" },
  { code: "brx", label: "Bodo", native: "बड़ो", group: "official", fallback: "hi" },
  { code: "doi", label: "Dogri", native: "डोगरी", group: "official", fallback: "hi" },
  { code: "ks", label: "Kashmiri", native: "کٲشُر", group: "official", fallback: "ur", dir: "rtl" },
  { code: "kok", label: "Konkani", native: "कोंकणी", group: "official", fallback: "mr" },
  { code: "mai", label: "Maithili", native: "मैथिली", group: "official", fallback: "hi" },
  { code: "mni", label: "Manipuri", native: "ꯃꯩꯇꯩꯂꯣꯟ", group: "official", fallback: "en" },
  { code: "ne", label: "Nepali", native: "नेपाली", group: "official", fallback: "hi" },
  { code: "sa", label: "Sanskrit", native: "संस्कृतम्", group: "official", fallback: "hi" },
  { code: "sat", label: "Santali", native: "ᱥᱟᱱᱛᱟᱲᱤ", group: "official", fallback: "hi" },
  { code: "sd", label: "Sindhi", native: "سنڌي", group: "official", fallback: "ur", dir: "rtl" },
  { code: "ur", label: "Urdu", native: "اردو", group: "official", fallback: "hi", dir: "rtl" },
  { code: "bho", label: "Bhojpuri", native: "भोजपुरी", group: "regional", fallback: "hi" },
  { code: "raj", label: "Rajasthani", native: "राजस्थानी", group: "regional", fallback: "hi" },
  { code: "hne", label: "Chhattisgarhi", native: "छत्तीसगढ़ी", group: "regional", fallback: "hi" },
  { code: "bgc", label: "Haryanvi", native: "हरियाणवी", group: "regional", fallback: "hi" },
  { code: "tcy", label: "Tulu", native: "ತುಳು", group: "regional", fallback: "kn" },
  { code: "kha", label: "Khasi", native: "Khasi", group: "regional", fallback: "en" },
  { code: "lus", label: "Mizo", native: "Mizo ṭawng", group: "regional", fallback: "en" },
] as const;
export type Lang = (typeof LANG_LIST)[number]["code"];
export type LangInfo = {
  code: Lang;
  label: string;
  native: string;
  group: "main" | "official" | "regional";
  fallback?: Lang;
  dir?: "rtl";
};
export const LANGS: readonly Lang[] = LANG_LIST.map((l) => l.code);
const INFO = Object.fromEntries(LANG_LIST.map((l) => [l.code, l as LangInfo])) as Record<Lang, LangInfo>;

export const langInfo = (lang: Lang): LangInfo => INFO[lang];

// the lang's own entry in a table, else its fallback's, ... else English
export function inLang<T>(table: Partial<Record<Lang, T>>, lang: Lang): T {
  for (let l: Lang | undefined = lang; l; l = INFO[l]?.fallback) {
    const v = table[l];
    if (v !== undefined) return v;
  }
  return table.en as T;
}

// the language picker: the five main ones, then the rest of the Eighth Schedule, then more regional ones
export const LANG_GROUPS: [string, LangInfo[]][] = [
  ["Main", LANG_LIST.filter((l) => l.group === "main")],
  ["Other official languages", LANG_LIST.filter((l) => l.group === "official")],
  ["More regional languages", LANG_LIST.filter((l) => l.group === "regional")],
].map(([name, ls]) => [
  name as string,
  [...(ls as LangInfo[])].sort((a, b) => a.label.localeCompare(b.label)),
]);

// Asked when a button needs the owner's login (server/auth.py). Tamil ... Odia: drafts, not yet reviewed; the
// other languages take their fallback's (inLang).
export const ASK_CODE: Partial<Record<Lang, string>> = {
  hi: "अपना Dhadkan कोड डालें",
  hi_latn: "Apna Dhadkan code daalein",
  mr: "तुमचा Dhadkan कोड टाका",
  gu: "તમારો Dhadkan કોડ નાખો",
  ta: "உங்கள் Dhadkan குறியீட்டை உள்ளிடுங்கள்",
  te: "మీ Dhadkan కోడ్ ఇవ్వండి",
  kn: "ನಿಮ್ಮ Dhadkan ಕೋಡ್ ನಮೂದಿಸಿ",
  ml: "നിങ്ങളുടെ Dhadkan കോഡ് നൽകുക",
  bn: "আপনার Dhadkan কোড দিন",
  pa: "ਆਪਣਾ Dhadkan ਕੋਡ ਪਾਓ",
  or: "ଆପଣଙ୍କ Dhadkan କୋଡ୍ ଦିଅନ୍ତୁ",
  en: "Enter your Dhadkan code",
};
