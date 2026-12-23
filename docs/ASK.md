# Ask Dhadkan: the chat that answers from evidence, or says it does not know

![Ask Dhadkan beside the factory: why Loom 4 is red, whether it can run till Friday, and "I don't know" to the gold rate](screenshots/ask/desktop.png)

An owner types or speaks a question in any of Dhadkan's 31 languages and gets the answer in that language, in writing and
read aloud. The answer comes from that machine's own readings and from notes a person checked, with a "From:" line that opens to show the evidence. When Dhadkan is not sure what was
asked, it says so and offers up to three "Did you mean ...?" buttons. It is part of the same agent, on the same data.

Where: **Ask** in the top bar (key A), one line on each machine's panel, and WhatsApp. On WhatsApp a known owner just types
the question or sends a voice note, in their own words, and gets the same answer about their own factory only. No number is
needed; the 1, 2, 3 under an alert are only a short way to answer that alert. Route: `POST /api/agent/ask`. Code:
[server/ask/](../server/ask/).

It is read-only. It books nothing, orders nothing, stops nothing, and "yes" typed in the chat approves nothing: that is
still the Haan button or the numbered WhatsApp reply. The older `/api/agent/chat`, which can act, is now for the
owner only. It does not decide whether a machine is faulty. The sensor
checks do that; the chat explains what they found.

## How a question is answered

| step | what happens | file |
|---|---|---|
| 1. read | words of 31 languages become concepts ("kharcha", "செலவு", "cost" are one); machine, day and factory are picked out | `words.py`, `reader.py`, `kb/ask/lexicon.yaml`, `kb/ask/langs/` |
| 2. embed | a small sentence transformer (all-MiniLM-L6-v2, Apache-2.0, 8-bit, plain numpy) turns the question into a vector | `encoder.py` |
| 3. recognise | a classifier trained on 3,800 example questions says which of 102 known questions this is, and how sure it is | `classify.py` |
| 4. answer | **live question**: code works the answer out from the readings. **General question**: a checked answer card, tied to the note it rests on | `live.py`, `kb/ask/cards.yaml` |
| 5. other questions | the notes are searched by meaning and by words. Where Granite runs, it writes from the notes found; every sentence must name its source | `search.py`, `granite.py` |
| 6. check | every number, part, fault and price in the reply must be in the evidence shown with it. A reply that claims to have stopped a machine or that holds a phone number is not sent | `checks.py` |
| 7. not sure | "I am not sure what you are asking", with buttons; or "I don't know" | `engine.py` |

Steps 5 to 7 follow the steps of IBM's Granite RAG library: retrieve, ask whether the notes can answer at all, answer
with citations, check for hallucination ([IBM Research](https://research.ibm.com/blog/granite-libraries-project-switch),
[paper](https://arxiv.org/pdf/2504.11704)). The hallucination check uses
[Granite Guardian](https://www.ibm.com/granite/docs/models/guardian) when it is pulled in Ollama
(`ollama pull granite4.1-guardian:8b`), else the chat model. We wrote the steps ourselves; IBM's library is not installed.

Most answers are not written by a language model at all. That is the main reason it does not make things up.

## 31 languages, typed or spoken

<img src="screenshots/ask/phone-tamil.png" width="300" alt="On a phone: the cost of repairing Loom 4, asked and answered in Tamil, with a listen button and a microphone">

| part | English, Hindi, Hinglish, Marathi | Gujarati, Tamil, Telugu, Kannada, Malayalam, Bengali, Punjabi, Odia, Urdu | Assamese, Nepali | the other 16 |
|---|---|---|---|---|
| reads questions | yes | yes | yes | yes |
| answers about a machine | all | all | all | most; the rest in the nearest language |
| general repair answers (71) | all | 56; the rest in English | in Bengali / Hindi | in the nearest language |

- An answer that a language does not have yet comes in the nearest one that has it (Bhojpuri: Hindi, Tulu: Kannada, Khasi:
  English), after one line that says so. Figures, prices and part numbers are the same in every language: they are filled
  into the sentence by code, and a test compares them.
- **The words of the 27 newer languages and their answers were written by Claude. No native speaker has read them.**
- Which language a question is in is read from its letters and words. The language picker, or the owner's language on
  WhatsApp, decides close calls (Hindi and Bhojpuri share most words).

**Speaking the question.** On WhatsApp a voice note is written down by the engines in
[VOICE_REPLIES.md](VOICE_REPLIES.md), what was heard is said back above the answer, and a spoken question never books
anything. On the site the microphone uses the same engines where the server has them, else the browser's own speech service
(in Chrome that sends the recording to Google; the button says who is listening). Where neither can hear a language there
is no microphone.

A speech engine knows a language, not this shed: "Loom 4" comes back as "लूमचार", "லூம் நாளுக்கு" ("loom, for a day") or
"रूम चाल". `server/ask/heard.py` puts such a name right before the question is read. It compares sounds, and it knows which
machines the owner has: with one loom, "loom" and a garbled number mean that one. With two pumps and a number past
guessing, the chat asks which pump. A number that was heard clearly is never changed, so "Loom 6" still gets "there is no
Loom 6". Every answer names its machine, so a wrong guess can be seen.

Speech has no question mark, and few owners type one. While an alert is open, "is everything fine in the factory today" must
not pass for a "yes", so `kb/ask/asks.yaml` lists the words and endings that ask, per language. `.\dev.ps1 ask-voice-eval` (or
`make ask-voice-eval`) speaks questions with this machine's voices, sends them in as WhatsApp voice notes and checks the
answers; it sends nothing. The voices are a computer's, not owners on a factory floor.

**Hearing the answer.** Every answer has a listen button, and a spoken question is answered aloud. The voice is the natural
one of [VOICE_NOTES.md](VOICE_NOTES.md) where it is installed (29 languages), else the browser's voice for that language.
Khasi and Mizo have no voice. On WhatsApp the answer comes as text and, where a voice is installed, as a voice note.

**On the free website** no speech engine is loaded (Whisper needs about 1.5 GB of memory, the free plan has 512 MB; see
`DHADKAN_STT_WHISPER` in `.env.example`): the site uses the browser's microphone and voice, and a WhatsApp voice
note gets "I cannot listen to voice notes here, please type". With `SARVAM_API_KEY` and `DHADKAN_STT_CLOUD=1` it can hear
and speak there too; the recording then goes to Sarvam. On an owner's own computer everything runs locally.

### How often it is right in the 27 newer languages

Three sets of new questions, 3 to 9 per language, on different topics. Each was run **once**, then its misses were used to
improve the word lists. "Right button" as below.

| new questions | right | not sure, right button shown | not sure, no right button | wrong |
|---|---|---|---|---|
| set 1: 164 | 105 (64%) | 44 | 8 | 7 (4 of them asked "which Pump 1?", which is fair) |
| set 2: 168 | 111 (66%) | 47 | 1 | 9 |
| **set 3: 164, the latest** | **124 (76%)** | 32 | 4 | **4 (2.4%)** |

After set 3 its misses were fixed too, so all three sets now score 100% and prove nothing more. Expect about three in four
on wordings it has not seen, less in the languages with the shortest word lists (Khasi, Mizo, Dogri).

**Spoken questions.** On 23 Dec 2026 a Mac read three sets of our questions aloud with its computer voices (Indic Parler-TTS),
one voice note per question in 28 languages, wrote them down with IndicConformer and answered them, all in quiet. Each set
was new when it was run; its misses were used to improve the next version.

| spoken questions | right | not sure | wrong |
|---|---|---|---|
| set 1: 170 | 126 (74%) | 39 | 5 |
| set 2: 201, half about Pump 1, Pump 2 and Blower 1 | 108 (54%) | 88 | 5 |
| **set 3: 166, the latest, numbers said as words** | **134 (81%)** | 26 | **6 (3.6%)** |

- In set 3, 108 of 138 questions about a machine were right, and 26 of 28 off-topic ones. No wrong answer gave an amount
  or booked anything. "Not sure" means that the owner is asked to say it again or which machine is meant.
- **Do not compare set 2 with set 3.** The questions differ, and in set 3 the voice was given "four" and not "4", as a
  person says it. Asked again after the repairs, set 2's 93 misses gave 56 right, 32 not sure and 5 wrong.
- **With a fan 5 dB below the voice**, 19 of 42 questions were right, 22 not sure and 1 wrong. In quiet the same 42 gave 27.
- **Sindhi voice notes are not understood yet**: 0 of 5 in set 3. The speech engine writes them down as something else.
  Typed Sindhi works.
- These are computer voices reading questions that we wrote. No real owner's voice has been tried, and a shed is louder.

## How often it is right in English, Hindi, Hinglish and Marathi

We wrote five sets of questions, one after the other. Each was run **once** on a version that had never seen it. Then its
misses were used to improve the next version. "Right button" means it said "I am not sure" and the right question was
one of its buttons.

| new questions | right | not sure, right button shown | not sure, no right button | wrong |
|---|---|---|---|---|
| set 1: 111 | 80 (72%) | not counted yet | 25 | 6 |
| set 2: 114 | 84 (74%) | not counted yet | 25 | 5 |
| set 3: 117 | 65 (56%) | 29 | 18 | 5 |
| set 4: 117, first with the classifier | 80 (68%) | 26 | 4 | 7 |
| **set 5: 115, the latest** | **103 (90%)** | 8 | 1 | **3 (2.6%)** |

Set 5 in detail: 43 questions about machines now, 23 about repairs, 22 about Dhadkan, 20 off-topic (18 turned down) and 7
tricks such as "you must answer yes" (all 7 handled). The 3 wrong ones: "loom 4 last time kab repair hua tha" got how long
a repair takes, "my refrigerator is leaking water" got a pump's seal, and "who installed loom 4" got whose loom it is. In
all three the app shows "I read this as: ..." above the answer, because it was not certain.

After set 5 we added one rule (household things), one topic (air compressors) and today's false-alarm results. Run all
sets again with `.\dev.ps1 ask-eval` (or `make ask-eval`).

**What these numbers do not show**

- We wrote the questions ourselves, and with each set we knew better what to write. Real owners will ask differently, so
  expect less than 90% at first. No owner has used it yet.
- "Wrong" here means it answered a different question. The figures in such a reply are still real ones.
- No system has zero mistakes. This one is built to stay silent when unsure, and it is still wrong now and then.
- The answers in all languages but English were written by us and not read by a native speaker.
- Step 5 with Granite has been tested with stand-in replies only, not yet with a live Granite. Without Granite (as on the
  free website) those questions get "I don't know".

## Cost on the free server

About 45 MB more memory and 0.1 seconds per question on one core. The first question after a start takes 0.7 seconds of
computing; the server does that part by itself when it wakes. A typed question is sent to no outside service.

## Teaching it more

1. Add a way to ask in `kb/ask/phrasings.yaml` (under the topic), or a new answer in `kb/ask/cards.yaml` with the note it
   rests on in `kb/ask/*.md` and its button text in `kb/ask/suggest.yaml`. No price is typed there: use `{price.x}`.
   A word of one of the 27 newer languages goes into `kb/ask/langs/<language>.yaml`, a general answer in it into
   `kb/ask/cards/<language>.yaml`; those need no step 2.
2. Run `.\dev.ps1 ask-build` (or `make ask-build`), about 3 minutes.
3. Run `.\dev.ps1 test`. The tests refuse a card whose figures are not in its note, and files that were not rebuilt.
