"""The languages Dragoman interprets, and the (source, target) pair a session runs in.

A direction is written "en-zh": source, then target. The two original ones may still be named
by their source alone ("en" = en-zh, "zh" = zh-en), which is what every caller passed before
pairs existed. Code that only cares about one side takes a language code; code that needs both
takes anything pair() accepts.

Adding a language: an entry in LANGS and its pairs in PAIRS here, then what docs/DEVELOPMENT.md
("添加一种语言") lists - a recognizer, reference voices, the per-language numbers in config.py.
"""
from typing import NamedTuple


class Lang(NamedTuple):
    code: str
    name: str      # in English: how the translation model's prompt and the judge name it
    spaced: bool   # words are separated by spaces; False = counted and cut by the character
    tts: str       # lang_code handed to Qwen3-TTS. mlx-audio knows the lowercase English names
    #                ("spanish"); anything else, "zh" and "en" included, means "detect it from the
    #                text" - which is what every zh / en number in TECH-STACK.md was measured with


LANGS = {lang.code: lang for lang in (
    Lang("zh", "Chinese", spaced=False, tts="zh"),
    Lang("en", "English", spaced=True, tts="en"),
    Lang("es", "Spanish", spaced=True, tts="spanish"),
)}
# the directions that have been built and measured (docs/TECH-STACK.md)
PAIRS = (("en", "zh"), ("zh", "en"), ("en", "es"), ("es", "en"), ("zh", "es"), ("es", "zh"))
_SHORT = {"en": "zh", "zh": "en"}   # a source named alone, and the target it implies


class Pair(NamedTuple):
    source: str
    target: str

    def __str__(self):
        return f"{self.source}-{self.target}"


def pair(direction, target=None):
    """Pair from "en-zh", "en" (the short form), ("en", "zh"), a Pair, or a source and a target."""
    if isinstance(direction, str):
        source, _, named = direction.partition("-")
        direction = (source, target or named or _SHORT.get(source))
    elif target and tuple(direction)[1] != target:
        raise ValueError(f"direction {tuple(direction)} and target {target!r} disagree")
    p = Pair(*direction)
    if tuple(p) not in PAIRS:
        raise ValueError(f"unknown direction {str(p) if p.target else p.source!r}: one of {', '.join(choices())}")
    return p


def choices():
    """Every spelling pair() takes, for argparse and the servers."""
    short = [s for s, t in PAIRS if _SHORT.get(s) == t]
    return short + [f"{s}-{t}" for s, t in PAIRS]


def tag(direction):
    """A name for files and cache keys: the source alone for the two original pairs (what the
    recorded benchmark data is keyed by), "src-tgt" otherwise."""
    p = pair(direction)
    return p.source if _SHORT.get(p.source) == p.target else str(p)


def spaced(code):
    return LANGS[code].spaced
