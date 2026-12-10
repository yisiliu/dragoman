"""A glossary: terms the speaker is expected to use, each with the translation to use for it.

One file, `source<TAB>target` per line (a line with no target only helps the recognizer;
`#` starts a comment). It feeds both ends of the cascade:
  hotwords()  the source terms spelled in the recognizer's own token pieces, for sherpa-onnx
              hotword boosting (names are what the recognizers get wrong)
  present()   the pairs whose source occurs in the text being translated, for the MT's
              terminology template
"""
import itertools
import re

from dragoman.langs import spaced

_PUNCT = re.compile(r"[^\w\s]|_")


def load(path):
    terms = []
    with open(path, encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if line and not line.startswith("#"):
                src, _, tgt = line.partition("\t")
                terms.append((src.strip(), tgt.strip()))
    return terms


def _norm(text, lang):
    text = _PUNCT.sub(" ", text).lower()
    return f" {' '.join(text.split())} " if spaced(lang) else re.sub(r"\s+", "", text)


def count(term, text, lang):
    """Occurrences of `term` in `text` (`lang` is the text's language): whole words for
    English, substrings for Chinese; case and punctuation do not matter."""
    needle = _norm(term, lang)
    return _norm(text, lang).count(needle) if needle.strip() else 0


def present(terms, text, lang):
    """The (source, target) pairs to hand the MT for this text, longest source first. A term
    that only occurs inside a longer one ("BERT" in "multilingual BERT") is left out."""
    found, rest = [], _norm(text, lang)
    for src, tgt in sorted(terms, key=lambda p: -len(p[0])):
        needle = _norm(src, lang)
        if tgt and needle.strip() and needle in rest:
            found.append((src, tgt))
            rest = rest.replace(needle, " | ")
    return found


def _spellings(word, vocab, k):
    """Up to k ways to write `word` in vocabulary pieces, fewest pieces first. The recognizers
    ship a token table but not the tokenizer model, so the one true split is not known."""
    w = "▁" + word
    best = [[[]]] + [[] for _ in w]
    for i in range(1, len(w) + 1):
        ways = [s + [w[j:i]] for j in range(max(0, i - 16), i) if w[j:i] in vocab for s in best[j]]
        best[i] = sorted(ways, key=lambda s: (len(s), s))[:k]
    return best[-1]


def hotwords(terms, vocab, per_word=3, per_term=6):
    """Hotword lines (space-separated pieces) for sherpa-onnx. Chinese characters are one
    piece each; a Latin word may be split several ways, and every way is listed."""
    lines = []
    for src, _ in terms:
        words = re.findall(r"[一-鿿]|[^\s一-鿿]+", _PUNCT.sub(" ", src))
        ways = [_spellings(w, vocab, per_word) for w in words]
        if not words or not all(ways):
            continue  # a character the recognizer cannot write
        for combo in itertools.islice(itertools.product(*ways), per_term):
            pieces = [p for word in combo for p in word]
            if len(pieces) > 1:  # boosting one everyday piece would fire everywhere
                lines.append(" ".join(pieces))
    return lines


_ACRONYM = re.compile(r"(?<![A-Za-z])[A-Z]{2,6}(?:&[A-Z]{1,3})?(?![A-Za-z])")
# said as words in the other language, not as letters: states and unions, clock and filler
# words, Roman numerals. Anything else can be forced the other way with a glossary line.
_NOT_NAMES = set("US USA UK EU UN UAE USSR NATO WHO OK TV AM PM II III IV VI VII VIII IX XI XII".split())


def acronyms(source):
    """Letter names in `source` ("IBM", "MIT", "AT&T"), each once, in order: an interpreter
    says them as they are. The translation model expands some of them on its own
    (MIT -> 麻省理工学院, HSBC -> 汇丰银行, LLM -> 大语言模型)."""
    if not re.search(r"[a-z一-鿿]", source):
        return []  # all capitals: a headline, not a row of acronyms
    return list(dict.fromkeys(a for a in _ACRONYM.findall(source) if a not in _NOT_NAMES))
