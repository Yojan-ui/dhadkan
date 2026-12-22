# Ask Dhadkan: the chat that answers from evidence, or says it does not know

![Ask Dhadkan beside the factory: why Loom 4 is red, whether it can run till Friday, and "I don't know" to the gold rate](screenshots/ask/desktop.png)

An owner types a question in English, Hindi, Marathi or Hinglish. The answer comes from that machine's own readings and
from notes a person checked, with a "From:" line that opens to show the evidence. When Dhadkan is not sure what was
asked, it says so and offers up to three "Did you mean ...?" buttons. It is part of the same agent, on the same data.

Where: **Ask** in the top bar (key A), one line on each machine's panel, and WhatsApp (a known owner's question gets the
same answer, about their own factory only). Route: `POST /api/agent/ask`. Code: [server/ask/](../server/ask/).

It is read-only. It books nothing, orders nothing, stops nothing, and "yes" typed in the chat approves nothing: that is
still the Haan button or the numbered WhatsApp reply. The older `/api/agent/chat`, which can act, is now for the
owner only. It does not decide whether a machine is faulty. The sensor
checks do that; the chat explains what they found.

## How a question is answered

| step | what happens | file |
|---|---|---|
| 1. read | words of 4 languages become concepts ("kharcha", "खर्च", "cost" are one); machine, day and factory are picked out | `words.py`, `kb/ask/lexicon.yaml` |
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

## How often it is right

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
- The Marathi and Hindi answers were written by us and not read by a native speaker.
- Step 5 with Granite has been tested with stand-in replies only, not yet with a live Granite. Without Granite (as on the
  free website) those questions get "I don't know".

## Cost on the free server

About 45 MB more memory and 0.1 seconds per question on one core; the first question after a start takes 2 to 3 seconds
while the model loads. Nothing is sent to any outside service.

## Teaching it more

1. Add a way to ask in `kb/ask/phrasings.yaml` (under the topic), or a new answer in `kb/ask/cards.yaml` with the note it
   rests on in `kb/ask/*.md` and its button text in `kb/ask/suggest.yaml`. No price is typed there: use `{price.x}`.
2. Run `.\dev.ps1 ask-build` (or `make ask-build`), about 3 minutes.
3. Run `.\dev.ps1 test`. The tests refuse a card whose figures are not in its note, and files that were not rebuilt.
