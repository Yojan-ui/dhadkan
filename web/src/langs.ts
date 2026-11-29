// Owner languages, the same list as server/diagnosis.LANGS (Tamil ... Odia come from server/regional_langs.yaml).
export const LANGS = ["hi", "hi_latn", "mr", "gu", "ta", "te", "kn", "ml", "bn", "pa", "or", "en"] as const;
export type Lang = (typeof LANGS)[number];
