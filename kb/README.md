# Knowledge base

What Granite retrieves before it plans (server/kb.py). Two kinds of chunks:

- **These guides** (`kb/*.md`, one `## ` section = one chunk): symptoms, what the sound does, safe hand
  checks, what the mechanic does, prevention. Written by people, general maintenance practice for small
  motors, pumps, fans and gearboxes.
- **The fault cards** in `server/faults.yaml`, turned into one chunk per fault by code: part, price range,
  labour, warranty, misuse, with the source of every figure.

Rules (tested in tests/test_kb.py):

- No ₹ amount and no part number is written in a guide. Prices and part numbers come only from
  `server/faults.yaml` (and from the tools), so there is one place to correct them.
- A guide never tells anyone to let software stop a machine. Stopping is the owner's decision; a hand check
  is always done with the machine switched off and locked out by the person doing it.
- Each guide starts with front matter: `title`, `faults` (faults.yaml keys) and `machines` (pump, fan,
  valve, slider, gearbox, or `any`).

Rebuild the vector index after editing: `.\dev.ps1 kb-build` (or `make kb-build`). Without Ollama the
search still works, by keywords.

## `ask/`: what "Ask Dhadkan" answers from

Notes about Dhadkan itself and more shop notes (`*.md`), checked answers (`cards.yaml`), button texts (`suggest.yaml`), the
shared words (`lexicon.yaml`), the words and answers of 27 more languages (`langs/`, `cards/`), what makes a sentence a question (`asks.yaml`), ways to ask (`phrasings.yaml`), test questions (`eval_*.yaml`) and the built files
(`*.npz`). After an edit run `.\dev.ps1 ask-build` (or `make ask-build`). See [docs/ASK.md](../docs/ASK.md).
