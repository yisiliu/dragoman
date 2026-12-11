# Roadmap

What is open, as of 2026-12-11. Nothing here is scheduled; it is a list of what would make Dragoman better, roughly in order of how much it would help. The measurements behind it are in `docs/TECH-STACK.md` (Chinese).

The list of 2026-12-10 was worked through on 2026-12-11. What that pass did is at the end, with what each item was verified by; everything above it is still open.

## 1. Validation that has not happened

The system has been measured on synthetic speech, FLEURS read speech and a few recordings of real talks. It has not been used for real, and none of this can be done without people and hardware.

- A live session with a real microphone and loudspeaker. Only a fake loudspeaker has been tested.
- **The echo canceller (`dragoman live --aec`) on a real loudspeaker and microphone.** It was built and measured in a simulated room only: no loudspeaker distortion, no clock drift between the two devices. Whether it works in a room is unknown.
- Cancelling and switching direction with a person at the keyboard. Unit tests and a fake-clock session only.
- `dragoman broadcast` on phones (iOS Safari, Android) and on real Wi-Fi with tens of listeners; `--input-device` with a real line input.
- The Chrome extension loaded as an extension: tab-capture permission, popup and background messaging, subtitle injection, and now its English and Chinese locales. The audio page was tested inside an ordinary web page.
- Spanish, by someone who speaks it: the four preset voices reading Spanish were checked by a recognizer, not by ears; the output was scored by chrF, not by a judge who knows the language.
- Accents, far-field microphones, several speakers talking over each other, background music.
- Any Mac other than an M3 Max with 128 GB. Memory and speed on smaller machines are unknown.
- The continuous-integration workflow has not run yet (it runs on GitHub, on the first push that contains it).

Reports from any of these are useful even without a fix; there is an issue template for them.

## 2. More languages

Spanish was added by following `docs/DEVELOPMENT.md` §6b, which is now the checklist. The recognizer that came with it (Nemotron-3.5 multilingual) also covers German, French, Japanese and Korean, and the translation model covers them too, so each of those needs: an entry in `langs.py`, reference voices generated and checked, the per-language numbers in `config.py`, a FLEURS run in both directions, and someone who can listen.

Open for Spanish itself:

- Glossary hotwords have not been tried with the multilingual recognizer.
- The pitch thresholds that pick a voice of the speaker's gender were calibrated on English and Chinese.
- The unit sizes are English's, copied. English → Spanish comes out in units of 4.8 words on average, which may sound chopped.
- The multilingual recognizer exists only as an int8 export; for the English model int8 costs about 5 points of WER.

## 3. Quality

- **Recognition of proper nouns is the bottleneck.** The same translator scores 97–99 on reference transcripts and 75–81 on real recognition. The glossary helps for terms known in advance; names nobody listed are still misheard.
- A more accurate recognizer (Confucius4-R2T2) exists and is used for files, but it runs on the GPU and falls behind when the desktop is busy. Neural Engine ports of it exist; none has been run here.
- Word error rates are now printed twice, with and without numbers (16.7% and 11.6% on the English set), because the reference writes "11:35" where the recognizer says "eleven thirty five". A real normaliser that maps one form onto the other is still missing.

## 4. Latency

- English → Chinese does not speak mid-clause until 12 characters have accumulated (a unit that ends in punctuation goes out from 4), on purpose: shorter units broke the output inside clauses on a real lecture. On the bundled recording that is a median EVS of 4.2–4.7 s and a p90 of 6.3 s, above the 4.0 / 5.0 s gate the other directions keep; the gate for this direction was relaxed to 5.0 / 7.0 s on 2026-12-11. The delay itself is still open. Cutting before words that open a clause (但是, 因为, 通过 …) was tried on 2026-12-11: it fires 3–5 times in 100 sentences and moves the stream-level lag by 0.03 s, so it was not kept. What is needed is a boundary that exists in most clauses, which means knowing where words end.
- Smaller ASR chunks (160 ms) gained 0.6–0.9 s in simulation at a cost in quality (chrF 36.8 → 33.3 for English), but only 0.2–0.5 s for English → Chinese and nothing for Chinese → English with the real TTS. Tried for English and reverted because numbers were read out digit by digit.
- Feeding text into one TTS session incrementally would remove per-unit start-up, but mlx-audio has no interface for it.

## 5. Missing features

- Platforms other than Apple Silicon. MLX runs the TTS and one recognizer; the rest (sherpa-onnx, llama.cpp, and everything written here, the echo canceller included) is portable. It needs a second TTS backend behind `tts_worker.py` and a machine to measure it on.
- Encryption for `dragoman broadcast`. `--key` keeps out people who were not given the address, but page and key travel over plain http.
- Cancel and switch-direction buttons in the extension and on the listener page. The server understands `CANCEL` and `DIRECTION xx-yy`; only `dragoman live` has keys for them.
- In `dragoman broadcast`, switching direction for the whole room.

## 6. Known defects

- During `switch()`, about 1–3 s of speech is not interpreted while the other recognizer loads. Keeping both recognizers loaded would remove the gap at the cost of memory.
- The echo canceller needs about 10 s of interpretation playing before it has converged; until then the echo passes.
- `TtsProcess.drain()` can return early if a unit is handed over at the very moment the previous one finishes: the "idle" flag is set by one thread and cleared by another without a lock. Found by reading the code, not reproduced.
- `r2t2_llama.py` (an experiment that was not adopted) is still in the package, because `asr_worker.py` loads it for model folders ending in `-gguf`.
- `controller.Interpreter`, the Qwen prompt family in `mt_client.py` and the `local` / `mt` decisions are no longer on any shipped path. They stay as the baselines `simbench.py` compares against.

## What the 2026-12-11 pass did

Each line says how it was checked. "Simulated" and "unit tests" mean exactly that: see §1 for what still needs a person.

| Item of 2026-12-10 | State | Checked by |
|---|---|---|
| (source, target) language pair through the code | Done, behaviour unchanged | `simbench.py run --mt-cache` printed the same lines before and after, both directions |
| A second language | Spanish: en ↔ es, zh ↔ es | FLEURS, 30 sentences a direction, one run: numbers in TECH-STACK; `bench.py` end to end for en → es and es → en, backlog gate passes |
| Echo cancellation | `--aec`, experimental | Simulated room: recognizer WER 65% → 21% with an echo as loud as the speaker (17% without echo); one fake-clock session with the interpreter's own output fed back into its microphone |
| Cancel; switch direction without restarting | `LiveInterpreter.cancel()` / `.switch()`, keys in `dragoman live`, commands over the socket | Unit tests; one fake-clock session through the library (cancel dropped 1.1 s of queued audio, the switch took 0.6 s). The socket commands and the keys were not exercised end to end |
| Authentication for `broadcast` | `--key`; only a program or a browser extension on this machine can be the source | Unit tests; a running broadcast probed over real sockets (403 / close 1008 without the key, the LAN address refused as a source) |
| English interface | CLI, listener page, extension: English or Chinese by locale | Unit test that no Chinese is left in the English help; the pages by reading them, not in a browser |
| Default models folder | `~/Library/Application Support/Dragoman/models` for a new install; an existing `~/Workspace/models/dragoman` keeps being used | Unit tests |
| Defects of §6 (dead recognizer, partial profile, query validation, blocking close, speaker clips, ignored arguments, diverging defaults, fixed ports, translation server left running) | Fixed; `dragoman stop` added | Unit tests, a session with a missing model |
| Legacy and bench-only modules in the package | Moved to `bench/` | Unit tests, replay |
| Script that fetches the benchmark data | `bench/fetch_data.py` | FLEURS Spanish was fetched with it |
| Continuous integration | `.github/workflows/tests.yml` | Not run yet |
| Document-level judging | `judge.py --window N` | Unit tests |
| Unverified licences | CAM++ and X-ASR are Apache-2.0 | Their model cards |
| Sentence-final numbers dropped | Not dropped: the number is said after a pause and counted to the next sentence by the per-sentence scorer | The recorded trace |
| WER without number normalisation | Reported both ways | Unit tests |
| Clause boundaries from function words | Tried, no gain, not kept | Replay, 100 sentences |
