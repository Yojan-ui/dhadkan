// Owner languages, the same list as server/diagnosis.LANGS (Tamil ... Odia come from server/regional_langs.yaml).
export const LANGS = ["hi", "hi_latn", "mr", "gu", "ta", "te", "kn", "ml", "bn", "pa", "or", "en"] as const;
export type Lang = (typeof LANGS)[number];

// Asked when a button needs the owner's login (server/auth.py). Tamil ... Odia: drafts, not yet reviewed.
export const ASK_CODE: Record<Lang, string> = {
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
