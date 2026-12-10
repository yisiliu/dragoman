# Dragoman

[中文](README.zh-CN.md)

*A dragoman was an interpreter at the Ottoman court and the embassies that dealt with it.*

Fully local Chinese ↔ English **simultaneous speech interpretation** for Apple Silicon. Speech goes in and the interpretation comes out as speech, in a cloned or preset voice, while the speaker is still talking. Every model runs on the machine; nothing is sent to a cloud service.

```
audio → VAD + streaming ASR → LocalAgreement policy → translation (Hy-MT2) → voice-clone TTS → audio
```

## What it can do

| Command | What it is for |
|---|---|
| `dragoman live` | Microphone in, interpretation out to your headphones |
| `dragoman file` | Interpret an audio file offline, producing time-aligned interpretation audio plus SRT subtitles |
| `dragoman serve` | WebSocket service, one interpretation per connection |
| `dragoman broadcast` | Meetings: one audio source, one interpretation. People on the same LAN open a web page on their phones to hear the interpretation or the original and read both subtitles |
| `extension/` | Chrome extension that interprets the audio of a browser tab (videos, web meetings) through `dragoman serve` |

Optional features:

- **Glossary** (`--glossary terms.tsv`): fixes how your terms are translated. In the live modes it also biases recognition towards them.
- **Voices**: a voice matched to the speaker's gender, a clone of the speaker, or a clone of a reference clip you supply.

## Where it stands

All numbers below were measured on one M3 Max (128 GB), plugged in. `docs/TECH-STACK.md` has every figure with its sample size and machine state.

- **Latency (EVS, ear–voice span).** Medians on the bundled test recordings, which are synthetic speech:
  - Chinese → English: about 2.4 s.
  - English → Chinese: about 4.2 s (p90 6.3 s). It deliberately waits longer before speaking, because on a real lecture shorter waits broke the interpretation mid-clause. On that lecture it measures about 3.9 s.
  - For comparison, published studies put human interpreters at roughly 3–4.6 s. Their methods differ, so treat this as ±1 s.
- **Quality.** Measured on FLEURS read speech:
  - Translating whole sentences from the reference transcript, an LLM judge scores 97–99 out of 100.
  - The full streaming system with real ASR scores 75–81.
  - Recognition (especially proper nouns) is the bottleneck, not translation.
- **Not done yet:**
  - There is no echo cancellation: **wear headphones**. A loudspeaker feeding the microphone gets its own output re-interpreted.
  - It has been tested on recordings of real speakers, but not live, with a real microphone and loudspeaker.
  - `dragoman broadcast` has not been tried on phones or real Wi-Fi. It has no authentication, so use it only on a trusted network.

## Requirements

- A Mac with Apple Silicon (MLX). Development and measurement used an M3 Max with 128 GB; smaller machines are untested. The translation model alone is 17 GB.
- Python 3.12. `pip install -e .` installs the pinned dependencies (`pyproject.toml`) and the `dragoman` command.
- `ffmpeg`.
- llama.cpp build b11064 (older builds fail with `unknown model architecture: 'hy_v3'`). `dragoman setup` downloads it.
- Node.js, only for the extension's tests.
- Models, 27 GB in all. `dragoman setup` downloads them:
  - It fetches every file from a pinned commit, resumes after an interruption, and never overwrites a file that is already there. `dragoman setup --list` shows what is missing without downloading.
  - `HF_ENDPOINT=https://hf-mirror.com` selects a Hugging Face mirror.
  - The CustomVoice TTS (4.5 GB) is only used to regenerate the test recordings; add `--dev` to get it.
  - The table in `docs/DEVELOPMENT.md` §5 lists where each model comes from, the folder it goes in, and its licence. Two are not under an open-source licence: Nemotron and Confucius4-R2T2 (see Licence below).
  - The default folder is `~/Workspace/models/dragoman/`; set `DRAGOMAN_MODELS` to use another.

The command-line output and all documentation except this page are in Chinese.

## Quick start

```bash
git clone https://github.com/yisiliu/dragoman && cd dragoman
python3.12 -m venv .venv && . .venv/bin/activate   # activate it again in each new terminal
pip install -e .                                 # installs the dragoman command into the venv
dragoman setup                                   # downloads the models and llama.cpp (27 GB), then runs check
dragoman check                                   # Python packages, models and tools: what is missing and where it goes
dragoman live --direction en                     # you speak English, you hear Chinese (wear headphones)
dragoman file talk.m4a --direction zh            # Chinese file → English interpretation + SRT
dragoman broadcast --direction en --list-devices # then: --input-device N; prints the URL for listeners
```

`--direction` names the **source** language.

### Installing with a coding agent

The steps above need no interactive input, so an agent (Claude Code, Codex and the like) can run them. A prompt that works:

> Clone https://github.com/yisiliu/dragoman and install it by following "Quick start" in its README. Install `ffmpeg` with Homebrew if it is missing. Run `dragoman setup` in the background (it downloads 27 GB; if it stops, run it again and it resumes), then run `dragoman check` and fix whatever it still marks ✗ until it prints 就绪.

`dragoman live` needs a person: it uses the microphone, and macOS asks for microphone permission the first time.

## Documentation

Everything below is in Chinese.

| File | What it covers |
|---|---|
| `docs/MANUAL.md` | User manual for `dragoman` |
| `docs/DEVELOPMENT.md` | Development guide: tests, benchmarks, models, troubleshooting |
| `docs/TECH-STACK.md` | Current design and every measured number. This is the source of truth |
| `docs/working-notes/` | Research notes (state of the art in ASR, TTS and simultaneous translation; how human interpreters perform) and the optimisation log. File paths in them predate the current layout |
| `docs/history/` | Dated snapshots of early design and research. Most of their conclusions have since been overturned; TECH-STACK.md is current |

## Tests

```bash
python -m unittest discover -s tests               # from the repository root; pure logic, no models needed, under 5 s
node --test extension/test/pcm.test.js
```

## Contributing

Issues and pull requests are welcome, in English or Chinese. [`CONTRIBUTING.md`](CONTRIBUTING.md) explains how to set up, what you can test without downloading models, and the rules the project works by. [`ROADMAP.md`](ROADMAP.md) lists what is open: validation that has not happened, what adding another language pair involves, missing features and known defects.

## Licence

The code is released under the **GNU General Public License v3.0 or later** (GPL-3.0-or-later; full text in `LICENSE`).

The models and tools are not part of this repository; each is used under its own licence:

| Licence | Components |
|---|---|
| Apache-2.0 | Hy-MT2 (translation), Qwen3-TTS (speech), X-ASR (Chinese ASR). For X-ASR, the licence of the author's repository holding the streaming files has not been checked |
| NVIDIA Open Model License | Nemotron (English ASR) |
| NetEase Youdao Model Use License Agreement, not an OSI licence | Confucius4-R2T2 (offline ASR, `dragoman file` only) |
| MIT | silero-vad, llama.cpp |
| Not verified | CAM++ speaker model, used for speaker tracking |

The audio in `bench/fixtures/` and `src/dragoman/assets/` was synthesised with the preset voices of Qwen3-TTS CustomVoice (Apache-2.0); the voice-pool clips were then time-stretched. None of it is a recording of a real person.

The English test text is the preamble of the [Leiden Declaration on Artificial Intelligence and Mathematics](https://leidendeclaration.ai/) (2026), and remains its authors' work.
