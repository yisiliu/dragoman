# Roadmap

What is open, as of 2026-12-10. Nothing here is scheduled; it is a list of what would make Dragoman better, roughly in order of how much it would help. The measurements behind it are in `docs/TECH-STACK.md` (Chinese).

## 1. Validation that has not happened

The system has been measured on synthetic speech, FLEURS read speech and a few recordings of real talks. It has not been used for real.

- A live session with a real microphone and loudspeaker. Only a fake loudspeaker has been tested.
- `dragoman broadcast` on phones (iOS Safari, Android) and on real Wi-Fi with tens of listeners; `--input-device` with a real line input.
- The Chrome extension loaded as an extension: tab-capture permission, popup and background messaging, subtitle injection. The audio page was tested inside an ordinary web page.
- Accents, far-field microphones, several speakers talking over each other, background music.
- Any Mac other than an M3 Max with 128 GB. Memory and speed on smaller machines are unknown.

Reports from any of these are useful even without a fix.

## 2. More language pairs

Today only Chinese ↔ English works, and the assumption is spread through the code. The pieces:

| Piece | State | What another language needs |
|---|---|---|
| Direction | One string names the source language and the target is the other one (`api.py`, `pipeline.py`, `offline.py`, `la_policy.py`, the CLI `choices`) | A (source, target) pair passed through. This is the first step and can be done with no change in behaviour |
| Streaming ASR | Nemotron (English only) and X-ASR (Chinese–English), chosen in `config.LIVE_ASR` | A streaming model for the source language that sherpa-onnx can run; entries in `asr_worker.BACKENDS` (and a loader branch if it is a new model family), `setup_models.py` and `cli.check_items` |
| Translation | Hy-MT2 with its fixed template; the target language name comes from `mt_client.HYMT_LANG` | `HYMT_LANG` is keyed by source language, so it has to be re-keyed by target; `unfinished()` picks the ellipsis by language. And the model has to cover the pair (check its model card) |
| Segmentation and agreement | Sentence ends, clause breaks, word joining are written per language in `la_policy.py`, `align.py`, `offline.py`, `stable_prefix.py`, `glossary.py`; unit sizes are in `config.BY_DIRECTION` | Rules for the new language: does it use spaces, what ends a sentence, how long a speakable unit is |
| TTS | Qwen3-TTS Base cloning; reference clips `assets/ref_<lang>` and `assets/voices/<name>.<lang>` exist for `zh` and `en` only | Reference clips made with `bench/make_fixtures.py` and `make_voices.py`, if the TTS speaks the language (check its model card), and a talking pace in `tempo.py` and `voices.py`. Those two scripts hard-code Chinese and English text, and `tempo.ref_tempo` and `config.clone_setup` treat any text without CJK characters as English |
| Speaker tracking | CAM++ zh-en embeddings; pitch thresholds for gender calibrated on FLEURS English and Chinese | Re-checking with `bench/spkbench.py` on the new language |
| Benchmarks | FLEURS `en_us` and `cmn_hans_cn`; scoring counts Chinese in characters and English in words | The FLEURS split for the language, and a tokenisation in `latency.py` and `simbench.py` |

A good first pull request is the refactor alone: introduce the language pair, keep zh ↔ en as the only values, and show that `simbench.py run --mt-cache` prints the same lines before and after. The second adds one language with its numbers.

## 3. Quality

- **Recognition of proper nouns is the bottleneck.** The same translator scores 97–99 on reference transcripts and 75–81 on real recognition. The glossary helps for terms known in advance; names nobody listed are still misheard.
- A more accurate recognizer (Confucius4-R2T2) exists and is used for files, but it runs on the GPU and falls behind when the desktop is busy. Neural Engine ports of it exist; none has been run here.
- Sentence-final numbers are sometimes dropped on the ACL talks ("an F1 score of eighty six"); the cause has not been looked for.
- WER is computed without normalising numbers, so it is pessimistic.

## 4. Latency

- English → Chinese does not speak mid-clause until 12 characters have accumulated (a unit that ends in punctuation goes out from 4), on purpose: shorter units broke the output inside clauses on a real lecture. On the bundled recording this misses the project's own EVS gate (median 4.2 s against 4.0 s, p90 6.3 s against 5.0 s). Either the gate or the policy should change; a policy that finds clause boundaries from function words rather than a character count is one idea.
- Smaller ASR chunks (160 ms) gained 0.6–0.9 s in simulation at a cost in quality (chrF 36.8 → 33.3 for English), but only 0.2–0.5 s for English → Chinese and nothing for Chinese → English with the real TTS. Tried for English and reverted because numbers were read out digit by digit.
- Feeding text into one TTS session incrementally would remove per-unit start-up, but mlx-audio has no interface for it.

## 5. Missing features

- **Echo cancellation.** Without it a loudspeaker near the microphone gets re-interpreted, so headphones are mandatory.
- Cancelling or interrupting an interpretation that is under way; switching direction without restarting.
- Authentication for `dragoman broadcast`. Anyone on the network can listen, and with no input device the first client to connect as a source becomes the source.
- A command-line interface and web pages in English. The CLI help and output, the listener page and the extension are in Chinese.
- A default models folder that follows platform conventions. It is `~/Workspace/models/dragoman` unless `DRAGOMAN_MODELS` is set.
- Platforms other than Apple Silicon. MLX runs the TTS and one recognizer; the rest (sherpa-onnx, llama.cpp) is portable.

## 6. Known defects

Found by reading the code, not by reproducing them; none has a fix yet.

- `LiveInterpreter`: if the ASR child process dies (a missing model, for instance), the controller thread exits silently and `feed()` can then block on a full queue; the bench pipeline raises an error in the same situation. Neither path has a timeout on TTS start-up.
- `LiveInterpreter(profile=…)` replaces the whole profile, so a dict with only the keys you want to change fails in `start()` with a `KeyError`.
- `dragoman serve`: an unknown `?direction=` or `?layout=` ends the connection with an exception instead of an error message, and an unknown `?voices=` silently behaves as `pool`. Closing a session blocks the event loop while it drains, which stalls other sessions.
- The translation server is left running after `dragoman` exits. That is deliberate today (the next start is instant, and `simbench.py run` relies on it), but nothing stops it or says so. `mt_server.alive()` accepts any server that answers on port 8090, whatever model it serves.
- `--voices speaker` writes clips of the speaker's voice to a temporary folder and does not delete them.
- `LiveInterpreter(idle_flush_sec=…)` is accepted and ignored. The `mt_port` profile key moves the client but not the server, and `mt_model` is read by nothing.
- `pipeline.py` carries defaults that differ from the shipped configuration. `bench.py` (default profile) and `demo.py` override them; `bench.py --profile sentence` still runs on them.
- Ports 8090 (translation) and 8089 (judge and legacy policies) are fixed in the code.

## 7. Clean-up

- Legacy code kept for comparison and no longer on any shipped path: `live.py`, `controller.Interpreter`, the Qwen prompt family in `mt_client.py`, the `local` and `mt` decisions. `r2t2_llama.py` and `t3po_policy.py` are records of experiments that were not adopted.
- Bench-only modules (`pipeline.py`, `metrics.py`, `latency.py`, `playback.py`) are installed with the package.
- A script that fetches the benchmark datasets. Today that is done by hand (`docs/DEVELOPMENT.md` §4).
- Continuous integration for the unit tests and the extension tests.
- Per-sentence scoring does not work on continuous speech without pauses; a document-level judge or re-segmentation is needed.
- The licences of two downloaded models have not been verified (the CAM++ speaker model, and the repository holding the streaming X-ASR files).
