"""A glossary: terms the speaker is expected to use, each with the translation to use for it.

One file, `source<TAB>target` per line (a line with no target only helps the recognizer;
`#` starts a comment). It feeds both ends of the cascade:
  hotwords()  the source terms spelled in the recognizer's own token pieces, for sherpa-onnx
              hotword boosting (names are what the recognizers get wrong)
  present()   the pairs whose source occurs in the text being translated, for the MT's
              terminology template
  restore()   the recognized text with near misses of a term put back in the glossary's
              spelling, so present() finds them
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


def given(glossary):
    """What a caller hands over as "the glossary" -> [(source, target)]: the path of a file, or
    the pairs themselves (a glossary kept by the page: glossaries.pairs)."""
    if not glossary:
        return []
    if isinstance(glossary, str):
        return load(glossary)
    return [(s, t) for s, t in glossary]


def context(terms, limit=1000):
    """The source terms as the text an LLM-based recognizer (R2T2) is given as its system prompt: it
    has no hotword boosting, but it spells what it has just read. On the ACL talks (16 min, 46 terms of
    which 23 are never said, 561 characters) terms heard went from 77 to 100 of 107 and WER from 10.3%
    to 8.5%, with 4 false mentions against 1; single run each, 2026-12-24. Longer lists were not
    measured, and every step reads the prompt again: hence the limit, in characters."""
    return ", ".join(prompted(terms, limit))


def prompted(terms, limit=1000):
    """The source terms context() uses: the first that fit, each once."""
    out, size = [], 0
    for src, _ in terms:
        if src and src not in out and size + len(src) + 2 <= limit:
            out.append(src)
            size += len(src) + 2
    return out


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


def _letters(text):
    return re.sub(r"[^a-z0-9]", "", text.lower())


def _edits(a, b, limit):
    """Edit distance between a and b, or limit + 1 once it is known to exceed limit."""
    if abs(len(a) - len(b)) > limit:
        return limit + 1
    row = list(range(len(b) + 1))
    for i, x in enumerate(a, 1):
        row, prev = [i], row
        for j, y in enumerate(b, 1):
            row.append(min(prev[j] + 1, row[j - 1] + 1, prev[j - 1] + (x != y)))
        if min(row) > limit:
            return limit + 1
    return row[-1]


RESTORE_MIN, RESTORE_NAME_MIN, RESTORE_EDITS = 6, 8, 2


def restore(terms, text, lang):
    """`text` with near misses of a glossary term rewritten as the term. Two kinds, spaced
    languages only: a term the recognizer wrote apart ("data set" for dataset), and a name
    (a term with a capital past its first letter) it misspelled by at most RESTORE_EDITS
    letters ("BIOS TMCRF" for BiLSTM-CRF). Ordinary words are never matched loosely
    ("retrained" is not "pretrained"), short terms never at all ("BPR" may not be BPE)."""
    if not spaced(lang):
        return text
    keyed = [(src, _letters(src), any(c.isupper() for c in src[1:]))
             for src, _ in sorted(terms, key=lambda p: -len(p[0]))]
    keyed = [(src, key, name and len(key) >= RESTORE_NAME_MIN) for src, key, name in keyed if len(key) >= RESTORE_MIN]
    words = text.split()
    keys = [_letters(w) for w in words]
    out, i, changed = [], 0, False
    while i < len(words):
        best = None
        for src, key, name in keyed:
            for n in (1, 2, 3):
                if i + n > len(words):
                    break
                win = "".join(keys[i:i + n])
                if win == key:
                    cost = 0 if n > 1 or name else None
                elif name and win[:1] == key[:1]:
                    cost = _edits(win, key, RESTORE_EDITS)
                else:
                    cost = None
                if cost is not None and cost <= RESTORE_EDITS and (best is None or cost < best[0]):
                    best = (cost, n, src)
        if best:
            _, n, src = best
            lead = re.match(r"\W*", words[i]).group()
            trail = re.search(r"\W*$", words[i + n - 1]).group()
            new = lead + src + trail
            changed = changed or new != " ".join(words[i:i + n])
            out.append(new)
            i += n
        else:
            out.append(words[i])
            i += 1
    return " ".join(out) if changed else text
