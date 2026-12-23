# Dhadkan. From a fresh clone: make setup && make demo-data && make demo
PY      ?= .venv/bin/python
# Python 3.12 builds the venv (TensorFlow wheels); override with make setup PYTHON=/path/to/python3.12
PYTHON  ?= $(shell command -v python3.12 2>/dev/null || command -v python3 2>/dev/null)
PORT    ?= 8600
WEB_SRC := $(shell find web/src web/index.html web/public -type f 2>/dev/null) web/package.json web/vite.config.ts

.PHONY: setup data data-more more-data bearings before-after classifiers false-alarms noise-test which-machine compressor demo-data train results demo demo-ims serve dev test lint fmt clean compare rul mill mill-pack eval-agent llm-check kb-build kb-search ask-build ask-eval demo-agents tunnel live-trial fan-trial voice-models voice-samples voice-reply-eval ask-voice-eval tts-eval wa-web lyzr-setup device-key bench-before bench

setup:                       ## venv, Python and web dependencies
	@$(PYTHON) -c 'import sys; sys.exit(0 if sys.version_info[:2] >= (3, 12) else "Python 3.12+ needed: make setup PYTHON=/path/to/python3.12")'
	@$(PYTHON) -c 'import sys; v = sys.version_info[:2]; v != (3, 12) and print(f"note: Python {v[0]}.{v[1]}; tested on 3.12")'
	$(PYTHON) -m venv .venv
	$(PY) -m pip install -q -r requirements.txt -r requirements-dev.txt
	cd web && npm ci

data:                        ## DCASE 2020 Task 2 (test split + training subset), NASA IMS, CWRU, MIMII DUE gearbox
	$(PY) -m data.real
	$(PY) -m data.download

demo-data:                   ## only the clips the dashboard replays (198 MB, ~6 min on a 0.6 MB/s link); Demo mode needs none
	$(PY) -m data.real demo
	$(PY) -m data.download

train:                       ## anomaly models, fault-type classifier, IMS run-to-failure, docs/RESULTS.md
	$(PY) -m edge.train
	$(PY) -m edge.faulttype
	$(PY) -m edge.ims
	$(PY) -m edge.results

results:                     ## regenerate docs/RESULTS.md from the newest evaluation records
	$(PY) -m edge.results

web/node_modules: web/package-lock.json
	cd web && npm ci
	@touch web/node_modules

web/dist/index.html: web/node_modules $(WEB_SRC)
	cd web && npm run build

demo: web/dist/index.html    ## backend + web app + demo replay, opens the browser
	$(PY) -m server.demo --port $(PORT)

demo-ims: web/dist/index.html  ## Digital Twin + NASA IMS bearing failure + agent (what npm run demo runs)
	$(PY) -m server.demo --port $(PORT) --ims

serve: web/dist/index.html   ## same, without starting the replay
	$(PY) -m server.demo --port $(PORT) --no-replay

dev: web/node_modules        ## backend on $(PORT) + Vite dev server with hot reload on 5173
	@trap 'kill 0' INT TERM; \
	$(PY) -m server.demo --port $(PORT) --no-replay --no-open & \
	cd web && npx vite --port 5173 --open

compare:                     ## choose the per-machine detector on selection units, report on held-out units
	$(PY) -m edge.compare

data-more:                   ## full DCASE 2020 train split, its unseen eval IDs, FEMTO + XJTU-SY bearings (docs/DATA_MORE.md)
	$(PY) -m data.real dcase2020-full dcase2020-eval femto xjtu

bearings:                    ## early warning on every run-to-failure bearing (IMS, FEMTO, XJTU-SY)
	$(PY) -m edge.bearings

before-after:                ## docs/DATA_MORE_RESULTS.md from the newest records
	$(PY) -m edge.before_after

more-data:                   ## the whole before/after run: capped compare, retrain, full compare, bearings, report
	DHADKAN_TRAIN_PER_ID=100 $(PY) -m edge.compare
	$(PY) -m edge.train
	$(PY) -m edge.compare
	$(PY) -m edge.bearings
	$(PY) -m edge.results
	$(PY) -m edge.before_after

false-alarms:                ## healthy-machine false alarms vs caught faults, before / after edge/confirm.py (after compare)
	$(PY) -m edge.quiet_eval

noise-test:                  ## shed-noise test: false alarms vs steady noise and bursts (NOISE=shed.wav for a real recording)
	$(PY) -m edge.noise_mix $(if $(NOISE),--noise "$(NOISE)",)

which-machine:               ## which machine made the sound: wrong-machine blame before / after edge/attribute.py
	$(PY) -m edge.attribute

compressor:                  ## the live app's detector on 9 hours of a real compressor (1.1 GB download; docs/COMPRESSOR.md)
	$(PY) -m edge.compressor --download

bench-before:                ## DCASE 2020 Task 2 official per-ID scores of the existing detectors (docs/BENCHMARK.md)
	$(PY) -m edge.dcase_official before

bench:                       ## machine-ID classifier on DCASE 2020, official protocol, 3 seeds (needs requirements-bench.txt; hours on a laptop)
	$(PY) -m pip install -q -r requirements-bench.txt
	$(PY) -u -m edge.idclf --seeds 0 1 2 --tag main
	$(PY) -m edge.bench_ensemble --seeds 0 1 2 --tag main

classifiers:                 ## supervised healthy/faulty + fault-type models, tested on unseen machines (after more-data)
	-$(PY) -m edge.pretrained fetch
	$(PY) -m edge.classify
	$(PY) -m edge.faultmodels
	$(PY) -m edge.before_after

rul:                         ## time to maintenance threshold, leave one NASA IMS bearing out
	$(PY) -m edge.rul

mill:                        ## the flour-mill story headless (owner auto-approves): docs/runs/flourmill_<UTC>.json
	$(PY) -m server.flourmill --auto

mill-pack:                   ## rebuild edge/models/flourmill_pack.npz from MIMII DUE gearbox recordings
	$(PY) -m server.flourmill --pack

eval-agent:                  ## the planner's scenarios on the mock policy; LIVE=1 runs them on local Granite (Ollama)
	$(PY) -m server.planner.evaluate $(if $(LIVE),--live,)
	$(PY) -m edge.results

llm-check:                   ## is Granite answering through Ollama? provider, model, latency, one real tool call
	$(PY) -m server.llm_check

voice-models:                ## optional voice notes: CPU torch, Indic Parler-TTS, sherpa-onnx, MMS and the speech models
	$(PY) -m pip install -q torch --index-url https://download.pytorch.org/whl/cpu
	$(PY) -m pip install -q -r requirements-voice.txt
	$(PY) -m scripts.fetch_voice_models

voice-samples:               ## the alert voice note in every owner language -> data/tts/samples, docs/runs/voice_<UTC>.json
	$(PY) -m scripts.voice_samples $(ARGS)

voice-reply-eval:            ## owners' voice-note replies, synthetic round trip (TTS -> STT -> intent) -> docs/runs/voice_reply_<UTC>.json
	$(PY) -m scripts.voice_reply_eval $(ARGS)

ask-voice-eval:              ## spoken questions, synthetic round trip (TTS -> WhatsApp voice note -> answer), sends nothing
	$(PY) -m scripts.ask_voice_eval $(ARGS)

tts-eval:                    ## compare the TTS engines on this machine -> docs/runs/tts_<UTC>.json
	$(PY) -m scripts.tts_eval

device-key:                  ## a signing key for a sensing device: make device-key NAME=esp-1 (add the line to DHADKAN_DEVICE_KEYS)
	$(PY) -m server.devicekeys $(or $(NAME),device-1)

tunnel:                      ## HTTPS for the phone's mic: cloudflared (or ngrok) to the backend, URL + QR code
	$(PY) -m scripts.tunnel --port $(PORT)

lyzr-setup:                  ## create the Lyzr Studio agent that writes WhatsApp alerts (LYZR_API_KEY in .env), then test it
	$(PY) -m tools.lyzr_agent setup

wa-web:                      ## link your own WhatsApp (scan the QR once) so alerts go out from your number
	cd tools/wa-web && npm install --no-audit --no-fund && npm start

live-trial:                  ## measure the stage trial: make live-trial M=A-F1 (docs/runs/live_<UTC>.json)
	$(PY) -m scripts.live_trial $(M)

fan-trial:                   ## the phone fan trial from /record/trial -> docs/FAN_TRIAL.md (make fan-trial T=<trial id>)
	$(PY) -m tools.fan_trial $(T)

demo-agents:                 ## two DEMO partner agents over A2A on :8701 (INJECT=1: the dealer tries a prompt injection)
	$(PY) -m server.a2a.demo_agents $(if $(INJECT),--inject,)

kb-build:                    ## embed the knowledge base (kb/*.md, faults.yaml) with granite-embedding
	$(PY) -m server.kb build

ask-build:                   ## Ask Dhadkan: rebuild its question vectors and classifier after a change in kb/ask (~3 min)
	$(PY) -m tools.ask_encoder questions
	$(PY) -m tools.ask_classifier

ask-eval:                    ## Ask Dhadkan: right, silent and wrong answers on every question set (docs/ASK.md)
	$(PY) -m server.ask.evaluate

kb-search:                   ## search the knowledge base: make kb-search Q="pump gravel noise"
	$(PY) -m server.kb search "$(Q)"

test:
	$(PY) -m pytest -q
	cd web && npm test --silent

lint:                        ## zero warnings everywhere
	$(PY) -m ruff check .
	$(PY) -m black --check -q edge server data tests tools scripts
	cd web && npx eslint . --max-warnings 0 && npx prettier --check . --log-level warn && npx tsc -b

fmt:
	$(PY) -m ruff check . --fix -q
	$(PY) -m black -q edge server data tests tools scripts
	cd web && npx prettier --write . --log-level warn

clean:
	rm -rf web/dist .pytest_cache .ruff_cache
