# Owners reply by voice note

An owner who cannot read or type answers a Dhadkan alert the way they answer anyone on WhatsApp: a voice note.
"Haan, kal bulao." Dhadkan hears it, understands it, says back what it understood (as text and as a voice note),
and books the mechanic only after the owner confirms. The whole loop, alert to repair, works without reading.

```
alert (text + voice note) ──► owner's voice note ──► speech-to-text ──► what they want ──► echo back
                                                     server/stt.py      server/voice_reply.py   "I heard: '...'.
                                                                                                 Call the mechanic
                                                                                                 tomorrow? Say yes."
                                                                          ──► "haan" ──► booked (logged approval)
```

## What it understands

| The owner says (any owner language)          | Dhadkan does                                                               |
| -------------------------------------------- | -------------------------------------------------------------------------- |
| yes / call / "haan, kal bulao"               | asks back "Shall I call a mechanic tomorrow?"; books only on a yes         |
| no / not now / "abhi mat bulao"              | no mechanic, says so. On a Stop-now or Replace alert it asks once more     |
| "band karo" (stop the machine)               | explains that only the owner can stop a machine; logs it; nothing else     |
| details / warranty                           | sends the details card / the claim steps, as the typed 3 / 4 do            |
| a question ("mistri kab aayega?")            | Ask Dhadkan answers it, in text and voice ([ASK.md](ASK.md)); books nothing |
| a sound ("khat-khat ho raha hai")            | a weak label on the machine, as before                                     |
| anything unclear ("kal", "theek hai, baad mein") | asks again: "Say yes, call, or no. Or send 1 or 2." Never guesses      |

| a yes / no to a coded follow-up ("order the part? 1 Q4B7 / 2 Q4B7") | yes: asks back once, then answers as "1 Q4B7"; no: answered at once |
| nothing heard                                | "Could not hear that clearly, please send it again or type"                |

Every voice note gets an answer: a sound description is said back ("I heard: '...'. Noted as how Loom 4 sounds").

Today, tomorrow and the day after ("aaj / kal / parso") are picked up and repeated in the echo.

**Why it always asks back before booking.** Speech-to-text mishears, more so on a noisy floor. A misheard
"nahi" booked as "haan" costs the owner money, so a voice note never books a paid visit on its own: the
owner's yes to the echo is the logged approval, exactly like a typed 1 (`tests/test_guardrails.py` rules).

## How it hears

`server/stt.py` tries, per language:

1. **AI4Bharat IndicConformer 600M** (local, MIT): trained on Indian speech in all 22 Eighth Schedule languages.
   Gated on Hugging Face: accept its terms at huggingface.co/ai4bharat/indic-conformer-600m-multilingual with the
   same account as `HF_TOKEN`. `DHADKAN_STT_INDIC=0` turns it off.
2. **faster-whisper small** (local): what voice notes always used. English, Khasi, Mizo, and the fallback. It needs about
   1.5 GB of memory, so a container with less, or any Render service, does not load it and asks the owner to type.
   `DHADKAN_STT_WHISPER=1` turns it on anyway (a bigger plan), `0` turns it off.
3. **Sarvam Saaras** (cloud, India): only when `SARVAM_API_KEY` is set **and** `DHADKAN_STT_CLOUD=1`, because the
   owner's audio then leaves the machine. Used as a second opinion when the local result could not be understood.

Every reply records which engine heard it (`heard_by`) and whether rules or Granite read it (`intent_source`).

## How it understands

By rules, not a model: `server/voice_intents.yaml` lists, per language, the spoken words for yes, call, no,
later, today, tomorrow, stop, details and claim. A "no" next to "call" negates it ("mat bulao", "கூப்பிட
வேண்டாம்"). Yes and no together means unclear. The owner's language's lists are used with English and Roman
Hindi (owners mix them in), never an unrelated language's ("हो" is yes in Marathi, a verb in Hindi).

Only when the rules cannot read a transcript does the local Granite model get a look, and its answer must be one
of a fixed list. A Granite "book" still waits for the owner's yes. No cloud LLM is involved.

**Try it on the site**: Demo mode panel, "Try a voice reply". Record yourself as the owner (or upload a voice note
saved from WhatsApp, or type), and the screen shows what Dhadkan heard, what it understood and what it would say
back. Nothing is sent. With the dry-run provider, "Send as the owner's reply" plays it into the real loop.
The microphone needs `http://127.0.0.1:8600` or https.

Without the screen: `GET /api/voice/understand?text=haan%20kal%20bulao&lang=hi_latn`, `POST /api/voice/try?lang=hi`
(a WAV body).
What this machine can hear: `GET /api/voice/replies`.

## Honest coverage

| Languages | Hears it with | Spoken-reply words | Echo written in |
| --- | --- | --- | --- |
| hi, mr, gu, ta, te, kn, ml, bn, pa, or, ur | IndicConformer, Whisper | draft (Claude) | own language |
| en | Whisper | draft | English |
| hi_latn | IndicConformer (as Hindi) | draft | Roman Hindi |
| ne | IndicConformer, Whisper | draft | Hindi |
| as | IndicConformer | thin | Bengali |
| kok | IndicConformer | thin | Marathi |
| brx, doi, mai, sa, sat | IndicConformer | thin | Hindi |
| ks, sd | IndicConformer | thin | Urdu |
| mni | IndicConformer | thin | English |
| bho, raj, hne, bgc | IndicConformer (as Hindi) | thin | Hindi |
| tcy | IndicConformer (as Kannada) | thin | Kannada |
| kha, lus | Whisper only (no Indian model) | thin | English |

"Draft" means Claude wrote the word lists and the echo; no native speaker has checked them yet. "Thin" means a
few words only: a clear "yes" or "no" works, anything longer is asked again. Native review of
`server/voice_intents.yaml` and the `voice_reply` blocks in `server/regional_langs.yaml` is the next step.

## Measured so far

`.\dev.ps1 voice-reply-eval` (or `make voice-reply-eval`) synthesises everyday replies with each language's
voice, runs them through each engine and the rules, and writes `docs/runs/voice_reply_<UTC>.json`. These are
**synthetic** voices in a quiet room, so a pass shows the pipeline works in that language, not real-world
accuracy. Real owners' recordings are needed for that.

No complete run is recorded yet: the first one on the Mac was still downloading its models.
