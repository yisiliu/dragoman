# Dragoman

[中文](README.zh-CN.md)

*A dragoman was an interpreter at the Ottoman court and the embassies that dealt with it.*

Fully local **simultaneous speech interpretation** for Apple Silicon: Chinese ↔ English, and Spanish as the first added language (English ↔ Spanish, Chinese ↔ Spanish; measured far less, see below). Speech goes in and the interpretation comes out as speech, in a cloned or preset voice, while the speaker is still talking. Every model runs on the machine; nothing is sent to a cloud service.

**[Hear it interpret](https://yisiliu.github.io/dragoman/)**: five real talks, among them Kennedy's Moon speech, each interpreted once in real time in a copy of the speaker's own voice; the page shows the delay of every phrase, mistakes included.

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
- **While it runs**: drop what has not been played yet (Enter in `dragoman live`, `CANCEL` over the socket), or switch direction without restarting.
- **Interface language**: the command line, the listener page and the extension are in English or Chinese, following the system (`DRAGOMAN_LANG=en|zh` overrides).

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
  - **Wear headphones.** A loudspeaker feeding the microphone gets its own output re-interpreted. `dragoman live --aec` is an experimental echo canceller that has only been verified in simulation (recognition errors 65% → 21% with an echo as loud as the speaker; 17% with no echo), never on a real loudspeaker and microphone.
  - It has been tested on recordings of real speakers, but not live, with a real microphone and loudspeaker.
  - `dragoman broadcast` has not been tried on phones or real Wi-Fi. `--key` keeps people without the address out, but the key travels in clear text: use it on a trusted network.
  - Spanish has been measured on 30 read sentences per direction only, and nobody has listened to its voices.

## Requirements

- A Mac with Apple Silicon (MLX), macOS 14 or later. There are two sets of models:

  | | Standard | Small (`DRAGOMAN_SIZE=small`) |
  |---|---|---|
  | For a Mac with | 48 GB or more; 32 GB is tight | 24 GB; 16 GB is tight |
  | **Memory while interpreting**, English → Chinese / Chinese → English | **26.7 / 26.0 GB** | **12.3 / 11.2 GB** |
  | – translation (llama-server) | 18.8 GB, Hy-MT2 30B-A3B Q4 | 5.3 GB, Hy-MT2 7B Q4 |
  | – speech synthesis | 5.1 GB, Qwen3-TTS 1.7B 8-bit | 4.0 GB, Qwen3-TTS 0.6B 8-bit |
  | – recognition, English / Chinese | 2.8 / 1.8 GB | the same models |
  | Models to download | 27 GB | 12.3 GB |
  | CPU | about 2 cores | about 2 cores |
  | GPU (M3 Max, 40 cores), English → Chinese | about 32% busy | about 34% busy |
  | Network | none once the models are there | none |

  - Peak of each process during one run per direction of `bench.py`, on an **M3 Max with 128 GB, the only machine measured**, 2026-12-31 (`bench/memwatch.py` repeats it). Which Mac each set is for is worked out from these numbers, not tested: macOS and a browser need several GB besides.
  - **The small set is probably a little worse.** An LLM judge gives its translator 3.5 points out of 100 less (English → Chinese, 95% interval −9.5 to +2.5) and 4.8 less (Chinese → English, −11.8 to +1.0): 30 sentences each, too few to settle it. Its voice was as close to the reference voice as the larger one by measurement; nobody has listened to it yet.
  - **The small set saves memory, not GPU.** It is no faster than the standard one, and on a slow GPU it is slower. Neither has been measured on a smaller chip. In a simulation where every translation call and the voice take four times as long (our guess for a base M-series chip), the translated text is 4.7–5.3 s behind the speaker with the small set and 3.4–4.2 s with the standard one, against 2.2–2.9 s for both on the M3 Max; the voice is 9–11 s behind instead of 4–6 s. It may also not keep up at all: a third of a 40-core GPU is more than the whole of a 10-core one. If you run it on such a Mac, please report what `bench.py` prints.
  - Set the variable for every command, `dragoman setup` included: `export DRAGOMAN_SIZE=small`. The app that `install.sh` places uses the standard set for now.
- Python 3.12. `pip install -e .` installs the pinned dependencies (`pyproject.toml`) and the `dragoman` command.
- llama.cpp build b11064 (older builds fail with `unknown model architecture: 'hy_v3'`). `dragoman setup` downloads it.
- Node.js, only for the extension's tests.
- Models, 27 GB in all (12.3 GB for the small set). `dragoman setup` downloads them:
  - It fetches every file from a pinned commit, resumes after an interruption, and never overwrites a file that is already there. `dragoman setup --list` shows what is missing without downloading.
  - `HF_ENDPOINT=https://hf-mirror.com` selects a Hugging Face mirror.
  - The CustomVoice TTS (4.5 GB) is only used to regenerate the test recordings; add `--dev` to get it.
  - The table in `docs/DEVELOPMENT.md` §5 lists where each model comes from, the folder it goes in, and its licence. Two are not under an open-source licence: Nemotron and Confucius4-R2T2 (see Licence below).
  - Spanish needs one more recognizer (475 MB): `dragoman setup --lang es`.
  - They go to the folder named by `DRAGOMAN_MODELS`; without it, to `~/Workspace/models/dragoman/` if that exists, else to `~/Library/Application Support/Dragoman/models`.

The documentation other than this page, `CONTRIBUTING.md` and `ROADMAP.md` is in Chinese.

## Quick start

**Without a terminal afterwards** (new; tested on one M3 Max so far). Paste this one line into Terminal once:

```bash
curl -fsSL https://raw.githubusercontent.com/yisiliu/dragoman/main/install.sh | sh
```

It installs Dragoman with its own Python (about 600 MB) and puts a Dragoman icon in the Applications folder of your home folder. Double-click the icon: a page opens in Chrome or Edge, downloads the models the first time (27 GB), and interprets live from the microphone. Wear headphones. In mainland China, put `DRAGOMAN_MIRROR=1` before `sh`. Details: [the manual](docs/MANUAL.md).

**From the source**, for the command line, the benchmarks and development:

```bash
git clone https://github.com/yisiliu/dragoman && cd dragoman
python3.12 -m venv .venv && . .venv/bin/activate   # activate it again in each new terminal
pip install -e .                                 # installs the dragoman command into the venv
dragoman setup                                   # downloads the models and llama.cpp (27 GB), then runs check
dragoman check                                   # Python packages, models and tools: what is missing and where it goes
dragoman live --direction en                     # you speak English, you hear Chinese (wear headphones)
dragoman file talk.m4a --direction zh            # Chinese file → English interpretation + SRT
dragoman broadcast                               # prints a QR code for listeners and a host page with all the settings
```

`--direction` names the **source** language; `en` is short for `en-zh` and `zh` for `zh-en`. The other pairs are written out: `en-es`, `es-en`, `zh-es`, `es-zh`.

### Installing with a coding agent

The steps above need no interactive input, so an agent (Claude Code, Codex and the like) can run them. A prompt that works:

> Clone https://github.com/yisiliu/dragoman and install it by following "Quick start" in its README. Run `dragoman setup` in the background (it downloads 27 GB; if it stops, run it again and it resumes), then run `dragoman check` and fix whatever it still marks ✗ until it prints "Ready" (就绪 on a Chinese system).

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
| Apache-2.0 | Hy-MT2 (translation), Qwen3-TTS (speech), X-ASR (Chinese ASR), CAM++ (speaker model, used for speaker tracking) |
| NVIDIA Open Model License | Nemotron (English ASR) |
| OpenMDW-1.1 | Nemotron-3.5 multilingual (Spanish ASR, optional) |
| NetEase Youdao Model Use License Agreement, not an OSI licence | Confucius4-R2T2 (offline ASR, `dragoman file` only) |
| MIT | silero-vad, llama.cpp |
| BSD-3-Clause; the FFmpeg libraries inside its wheel are a GPL build (x264, x265) | PyAV (reads recordings and video, `dragoman file` and the file page) |
| BSD-3-Clause | pypdf (the text of a PDF among a meeting's materials) |
| BSD-3-Clause (aiortc, aioice, pylibsrtp), Apache-2.0 (cryptography, pyOpenSSL, google-crc32c), MIT (pyee, ifaddr), ISC (dnspython) | aiortc and what it brings: WebRTC for the listeners of a broadcast |

The audio in `bench/fixtures/` and `src/dragoman/assets/` was synthesised with the preset voices of Qwen3-TTS CustomVoice (Apache-2.0); the voice-pool clips were then time-stretched. None of it is a recording of a real person.

The English test text is the preamble of the [Leiden Declaration on Artificial Intelligence and Mathematics](https://leidendeclaration.ai/) (2026), and remains its authors' work.
