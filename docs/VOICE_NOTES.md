# Voice notes in the owner's language

Every WhatsApp alert (and the daily digest) also goes out as a short **voice note** in the owner's own
language, so an owner who does not read can still hear what is wrong, what the fix costs and what to reply.
It plays like a voice message from a person: OGG / Opus, sent as push-to-talk through the WhatsApp link
(`tools/wa-web`), as audio through Meta / Twilio.

The note says exactly what the text says (the same template, never free LLM text), opens with a short
greeting in that language ("Namaste ji, this is Dhadkan, about your machine"), and is at most 30 seconds;
anything longer stays in the text. Code: `server/voice.py`. Try it: `.\dev.ps1 voice-samples` (or
`make voice-samples`), or the owner screen's listen button (`/api/voice/machine/<id>.ogg?lang=ta`).

## Which voice speaks which language

Each language has a chain of engines; the first that works speaks (`GET /api/voice/coverage` shows the chain
and what speaks on this machine now):

1. **Indic Parler-TTS** (AI4Bharat, Apache-2.0, runs locally, no paid key). A natural, human-sounding
   voice; the model card names the speaker for most languages (Divya for Hindi, Jaya for Tamil ...).
2. **Optional cloud voices**, used only when their key is in `.env`: Sarvam Bulbul v3 (`SARVAM_API_KEY`) and
   Google Chirp 3 HD (`GOOGLE_TTS_API_KEY`). `DHADKAN_VOICE_PREFER=cloud` tries them first.
3. **Small local voices** (Piper for Hindi, Meta MMS-TTS for 10 more): they work on any laptop but sound
   robotic, and MMS is licensed for non-commercial use only.
4. Nothing: **text only**.

Honest status for all 31 owner languages:

| Language | Best voice | How it should sound | Cloud fallback | Small local voice |
| --- | --- | --- | --- | --- |
| Hindi, Hindi (Roman script) | Parler (Divya / Rohit) | natural | Sarvam, Google | Piper |
| English | Parler (Mary / Thoma) | natural | Sarvam, Google | MMS |
| Marathi | Parler (Sunita / Sanjay) | natural | Sarvam, Google | MMS |
| Gujarati | Parler (Neha / Yash) | natural | Sarvam, Google | MMS |
| Tamil | Parler (Jaya) | natural | Sarvam, Google | MMS |
| Telugu | Parler (Lalitha / Prakash) | natural | Sarvam, Google | MMS |
| Kannada | Parler (Anu / Suresh) | natural | Sarvam, Google | MMS |
| Malayalam | Parler (Anjali / Harish) | natural | Sarvam, Google | MMS |
| Bengali | Parler (Aditi / Arjun) | natural | Sarvam, Google | MMS |
| Odia | Parler (Debjani / Manas) | natural | Sarvam | MMS |
| Urdu | Parler (unnamed voice) | natural | Google | none |
| Assamese | Parler (Sita / Amit) | natural | none | none |
| Nepali | Parler (Amrita) | natural | none | none |
| Maithili, Konkani, Sindhi | Parler (unnamed voice) | natural | none | none |
| Bodo | Parler (Maya / Bikram) | natural | none | none |
| Dogri | Parler (Karan) | natural | none | none |
| Sanskrit | Parler (Aryan) | natural | none | none |
| Manipuri | Parler (Laishram / Ranjit) | natural, **unverified** for Meitei Mayek script | none | none |
| Santali | Parler (unnamed voice) | natural, **unverified** for Ol Chiki script | none | none |
| Punjabi | Parler (Divjot / Gurpreet) | listed by AI4Bharat as unofficial: may be less clear | Sarvam, Google | MMS |
| Kashmiri | Parler (unnamed voice) | unofficial: may be less clear | none | none |
| Chhattisgarhi | Parler (Champa / Bhanu) | unofficial: may be less clear | none | none |
| Bhojpuri, Rajasthani, Haryanvi | Parler's **Hindi** voice reading the text | natural voice, Hindi accent | none | none |
| Tulu | Parler's **Kannada** voice reading the text | natural voice, Kannada accent | none | none |
| Khasi, Mizo | none | **text only**: no open or cloud voice covers them yet | none | none |

So: **29 of 31** languages get a natural voice; 22 of those are languages Parler was trained on, 3 are
"unofficial" in Parler, and 4 borrow a neighbouring language's voice. **Khasi and Mizo get text only.**

What else to know, plainly:

* **No native speaker has listened yet.** The voices are AI4Bharat's; the words they read are Claude's draft
  translations (server/regional_langs.yaml), not reviewed. For 16 "frame" languages the fault names in the
  alert still come from the fallback language (for example Hindi inside a Bodo alert, English inside a
  Manipuri one), and the voice reads them as written.
* **Speed.** Parler is a 0.9B model. On a laptop it takes seconds per sentence (Apple GPU / MPS on a Mac,
  slower on a plain CPU), so every note is cached: the same alert again is a file read. The record of a run is
  in `docs/runs/voice_*.json`.
* **Numbers.** Prices are said as people say them: "एक हज़ार दो सौ रुपये", "one thousand three hundred
  fifteen rupees"; part numbers digit by digit ("छह दो ज़ीरो पाँच"). Hindi-belt languages use Hindi numbers.
  The other languages used to leave digits to the voice. A check on 23 Dec 2026 showed that it reads them badly: "₹2300"
  could not be made out in any of 15 languages, "Loom 4" in 4 of 30 clips (as a word: 29 of 30). So every language now gets
  words, from `server/number_words.yaml`. They come from AI4Bharat's
  [indic-numtowords](https://github.com/AI4Bharat/indic-numtowords) (MIT), corrected where we found mistakes.
  Checked again as words, 61 of 66 prices were heard right in 22 languages, and "4" in all 22. Hindi said "तेईस सौ" for
  ₹2,300 and the "सौ" was lost, so it now says "दो हज़ार तीन सौ" (then 16 of 16 right in Hindi and its four neighbours). In one of those clips the voice
  left out "Loom 4", so the text message always names the machine too. Sindhi prices could not be made out (0 of 3). A computer
  listened, not a person.

## Setting it up

1. Accept the Indic Parler-TTS terms once at <https://huggingface.co/ai4bharat/indic-parler-tts> (free
   Hugging Face account), make a Read token at <https://huggingface.co/settings/tokens> and add
   `HF_TOKEN=hf_...` to `.env`.
2. `.\dev.ps1 voice-models` (Windows) or `make voice-models` (Mac / Linux): installs torch, Parler-TTS,
   sherpa-onnx and transformers 4.46.1, and downloads the models (about 4 GB) into `data/tts/models`.
3. `.\dev.ps1 voice-samples` makes the alert note in every language into `data/tts/samples/` and prints which
   voice spoke each one.

Settings in `.env`: `DHADKAN_VOICE=0` (text only), `DHADKAN_VOICE_GENDER=male`, `DHADKAN_VOICE_PREFER=cloud`,
`DHADKAN_TTS_<LANG>=<engine>` (for example `DHADKAN_TTS_TA=sarvam-ta`), `SARVAM_API_KEY`,
`GOOGLE_TTS_API_KEY`. The planner stays Granite-only: voice is text-to-speech of fixed templates, not a model
deciding anything.

## Samples

`docs/voice-samples/alert_<lang>.ogg`: the bearing-wear alert as an owner hears it (made on the Mac with
`python -m scripts.voice_samples <langs> --publish`).
