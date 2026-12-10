# Contributing to Dragoman

Issues and pull requests are welcome, in English or Chinese. [`ROADMAP.md`](ROADMAP.md) lists what is open, including known defects, and is the best place to pick something.

Most of the documentation is in Chinese (see the table in the README). Issue templates for bugs and for measurements from your own machine are under `.github/`; the unit tests and the extension tests run on every pull request (`.github/workflows/tests.yml`). `docs/DEVELOPMENT.md` is the developer guide and `docs/TECH-STACK.md` holds the current design and every measured number.

## Setting up

You need an Apple Silicon Mac, Python 3.12 and `ffmpeg`.

```bash
git clone https://github.com/yisiliu/dragoman && cd dragoman
python3.12 -m venv .venv && . .venv/bin/activate
pip install -e ".[bench]"        # the package, the dragoman command, and what the bench scripts import
python -m unittest discover -s tests     # under 5 s, no models needed
node --test extension/test/pcm.test.js   # only if you touch extension/
```

The unit tests are pure logic, so you can work on policy, segmentation, alignment, the CLI or the extension without downloading anything. Anything that runs a model needs `dragoman setup` (27 GB).

## What you can measure

| With | You can run |
|---|---|
| nothing | the unit tests, the extension tests |
| `dragoman setup` | `bench/bench.py` and `bench/demo.py` on the two bundled recordings, `bench/tts_bench.py` |
| `dragoman setup --dev` | `bench/make_fixtures.py`, `bench/make_voices.py` |
| `dragoman setup` plus `bench/fetch_data.py fleurs en zh` | `simbench.py`, `numbench.py`, `spkbench.py`, `aecbench.py` |
| … plus `fetch_data.py acl`, and RealSI fetched by hand | `termbench.py` |
| … plus a 26 GB judge model on port 8089, which `dragoman setup` does not download | `judge.py` |

Each row needs the rows above it. `docs/DEVELOPMENT.md` §4 says where each dataset comes from and where it goes. `simbench.py run` expects the translation server to be up on port 8090 already, and `spkbench.py` needs a stream made by `simbench.py prep`. Run the bench scripts from inside `bench/`, one at a time: they share the GPU and the CPU, and two at once distort each other's timings.

## Rules that the project runs on

These come from mistakes already made here.

1. **Measure before and after.** A change to behaviour needs numbers from the same benchmark before and after it. State the sample size, whether it was one run or several, and the machine state (plugged in, what else was using the GPU). If the measurement does not show a gain, the change does not go into the shipped configuration; say so and record the result (`docs/working-notes/dragoman-optimize.md` is the log).
2. **One source of configuration.** `src/dragoman/config.py` `product(direction)` is what ships. The live path, `bench.py` and `demo.py` all read it. Do not give a script its own defaults; use `--set key=value` for an A/B.
3. **Pure logic gets a unit test first.** Policy, chunking, alignment, timing and parsing live in modules that import no model (`la_policy.py`, `align.py`, `aec.py`, …; the benchmark's own logic sits beside the scripts in `bench/` and is tested through `tests/benchpath.py`). Write the failing test, then the code. Code that needs a model is checked with a benchmark instead.
4. **The parent process must not import `mlx` or `mlx_audio` at module level.** The TTS runs in a spawned child, and it hangs if the parent has initialised MLX. `tests/test_no_mlx_in_parent.py` guards this.
5. **Time is the source sample clock** (samples received / 16000), and latency ends when audio is *heard*, not when it is generated. Do not mix wall-clock time into it.
6. **No recordings of real people in the repository.** The bundled audio is synthetic. Your own reference clips and demo output go in `bench/demo-out/`, which is git-ignored.
7. **Do not bump the pinned dependencies** in `pyproject.toml` as part of another change. An upgrade is its own pull request, with before and after numbers.
8. **Every message a user sees comes in Chinese and English**: `t("中文", "English")` from `dragoman/i18n.py` in Python, the `T` table in `web/listen.html`, `_locales/` in the extension. `tests/test_i18n.py` fails if the English help still contains Chinese.
9. **If you change a model**, update `setup_models.py`, `config.py`, `cli.check_items`, the table in `docs/DEVELOPMENT.md` §5 and the licence table in both READMEs together. `tests/test_setup_models.py` checks only the first two.

Adding a language is a checklist of its own: `docs/DEVELOPMENT.md` §6b (Spanish was added by following it).

Keep `docs/TECH-STACK.md` in step with what you change: it is the statement of what the system currently does and how it measures.

## Pull requests

- Keep each one to a single purpose. Commit messages are in English and say why, with the measured numbers where there are any.
- Say what you ran and what you could not run. "Unit tests pass; no end-to-end run, I do not have the models" is a fine statement.
- Listening tests matter here and cannot be automated. If a change affects how the output sounds (unit size, tempo, voices), say whether you listened and to what.

## Licence

The code is GPL-3.0-or-later. By contributing you agree that your contribution is released under the same licence. Do not add code or data whose licence is incompatible with it, and name the licence of any model or dataset you introduce.
