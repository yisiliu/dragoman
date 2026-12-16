"""MT client: llama-server OpenAI-compatible streaming, with同传-mode prompts.

`translate(direction, text)`   — one-shot (legacy sentence policy only).
`interpret(direction, H, Y, S)` — the同传 completion contract:
    H = already-expressed source history, Y = already-spoken translation,
    S = new stable source not yet spoken.
    Returns {action, spoken_text, consumed_end}.
"""
import json
import math
import re
import time
import urllib.request

from dragoman.glossary import acronyms, present, restore
from dragoman.langs import LANGS, pair, spaced

INTERP_SYS = {
    "zh": ("你是资深同声传译（中→英），做实时口译的'是否开口'决策。\n"
           "H=你已经听过的、已经表达完的源语历史；Y=你已经说出的英文译文；"
           "S=本轮新确认的、还没说的中文源文。\n"
           "规则：\n"
           "1. 只要 S 已足以形成自然、可独立播报的英文从句/短句（通常 50-90 个源文符号）就应 WRITE，"
           "不要为了等整句而过度等待；句子框架（主语/谓语）可以从 H 补齐。\n"
           "2. 允许从 H 恢复明确的主语/谓语/指代，使当前片段成句（有依据补句）；禁止凭空补造事实。\n"
           "3. 后到的并列项可重提共同谓语；后到的修饰语可另起补充句；保留所有枚举项、否定、情态与作用对象。\n"
           "4. 若成句需要猜测尚未出现的原文，保留该部分并等待（WAIT）。\n"
           "5. 不得靠句号或套话伪造成句。\n"
           "{force_hint}"
           "严格输出一行 JSON（不要多余文字）："
           '{{"action":"WRITE或WAIT","spoken_text":"本轮可播报的英文译文","consumed_end":S中被完整表达的前缀字符数}}'),
    "en": ("You are a senior simultaneous interpreter (EN→ZH) deciding whether to speak now.\n"
           "H=source history already expressed; Y=Chinese translation already spoken; "
           "S=newly confirmed English source not yet spoken.\n"
           "Rules:\n"
           "1. WRITE as soon as S suffices for a natural, standalone Chinese clause or short "
           "sentence (typically 50-90 source chars); do not over-wait for the full sentence — "
           "complete the sentence frame (subject/predicate) from H.\n"
           "2. You may restore explicit subject/predicate/pronouns from H to complete the "
           "sentence (evidence-based completion); never fabricate facts.\n"
           "3. Reuse a shared predicate for later list items; start a supplement clause for later "
           "modifiers; keep all list items, negations, modality and targets.\n"
           "4. If completing requires guessing source not yet heard, keep that part and WAIT.\n"
           "5. Do not fake completeness with periods or filler.\n"
           "6. Output MUST be pure Chinese — absolutely no English words or code-switching.\n"
           "{force_hint}"
           "Output strictly one JSON line: "
           '{{"action":"WRITE or WAIT","spoken_text":"this round\'s speakable Chinese translation","consumed_end":number of chars of S fully expressed}}'),
}

FORCE_HINT = {
    "zh": "输入已结束：现在必须 WRITE，尽最大努力把 S 译成完整自然的英文；无法成句的尾部也一并输出。\n",
    "en": "Input has ended: you MUST WRITE now, translating S into complete natural Chinese; fold in any unspeakable tail.\n",
}


PROMPT_TMPL = {
    "zh": ("你是资深同声传译（中→英）。请将这段实时口译片段译为自然的英文：按英文语序重组意群（禁止逐词直译）、"
           "省略口语冗余与次要信息、对前文已出现的名词用代词指代、与之前片段自然衔接。只输出译文。\n{text}"),
    "en": ("You are a senior simultaneous interpreter working EN→ZH. Translate this live fragment into "
           "natural Chinese: reorganize into Chinese word order (never word-for-word), omit speech "
           "redundancy and secondary detail, use pronouns for already-mentioned referents, and connect "
           "naturally with the previous fragments. Output only the translation.\n{text}"),
}


SEGMENT_SYS = {
    "zh": ("你是资深同声传译（中→英）。讲话按意群逐段到达。H=此前的中文源文，Y=你已经说出的英文，"
           "S=新到的一段中文。只把 S 译成自然的英文口语，并与 Y 顺畅衔接：按英文语序重组、"
           "省略口语冗余、前文出现过的名词用代词指代。不要重复 Y 已说过的内容，不要添加 S 里没有的信息；"
           "保留所有数字、否定、专名与枚举项。S 若是不完整的片段，就译成自然的承接语。"
           "只输出英文译文，不要解释。"),
    "en": ("You are a senior simultaneous interpreter (EN→ZH). The speech arrives clause by clause. "
           "H=earlier English source, Y=the Chinese you have already spoken, S=the new segment. "
           "Translate ONLY S into natural spoken Chinese that continues smoothly from Y: reorder into "
           "Chinese word order, drop speech filler, use pronouns for referents already mentioned. "
           "Never repeat what Y already says, never add content that is not in S; keep every number, "
           "negation, name and list item. If S is a fragment, render it as a natural continuation. "
           "Output only the Chinese translation: no English, no notes."),
}


# Kept short on purpose: Qwen3.5 is a hybrid (recurrent-memory) model, so llama.cpp cannot
# reuse a cached prompt prefix and every call re-processes the whole prompt. At one call per
# ASR update, prompt tokens are the main latency cost (measured: 200 tokens = 0.4-1.2s).
PREFIX_SYS = {
    "zh": "同声传译，中译英。把 SRC 译成自然的英文口语，只输出译文。{rule}CONTEXT 是此前的内容，仅供参考。保留数字、否定和专名。",
    "en": ("Simultaneous interpreter, English to Chinese. Translate SRC into natural spoken Chinese; output "
           "only the translation. {rule}CONTEXT is earlier speech, for reference only. Keep numbers, "
           "negations and names."),
}
PREFIX_RULE = {
    ("zh", False): "SRC 还没说完：只译已有内容，不要猜后文，不要加句末标点。",
    ("en", False): "SRC is unfinished: translate only what is there, never guess ahead, no closing punctuation. ",
    ("zh", True): "", ("en", True): "",
}


# Hy-MT2 (Tencent, translation-only model) is trained on fixed instruction templates: its
# documented default form, and the "background information" form used to pass the preceding
# sentences as context. Only the 30B-A3B handles the latter: the 1.8B translated the whole
# template, background included, in 29 of 30 FLEURS utterances.
HYMT_CONTEXT = ("[Background Information]\n{ctx}\n\nPlease translate the following text into {lang}, taking "
                "the provided background information into consideration.\n\n[Source Text]\n{src}")
HYMT_PLAIN = ("Translate the following text into {lang}. Note that you should only output the translated "
              "result without any additional explanation:\n\n{src}")


# the model card's terminology form (note "must ONLY", not the plain form's "should only")
HYMT_TERMS = ("Reference the following translations:\n{pairs}\n\nTranslate the following text into {lang}. "
              "Note that you must ONLY output the translated result without any additional explanation:\n\n{src}")


def unfinished(source, lang):
    """Mark a source prefix (written in `lang`) as unfinished. A translation-only model cannot be told "this is
    a prefix": given 'including symbolic and neural methods for the generation' it invents a
    predicate, and does so identically on consecutive calls, so LocalAgreement speaks it.
    With a trailing ellipsis it stops where the source stops."""
    return source + (" ..." if spaced(lang) else "……")


def join_prefill(committed, out):
    """Full hypothesis from the forced prefix and the server's reply, whether or not the
    server echoes the prefix back."""
    return out if committed and out.startswith(committed) else committed + out


def strip_unfinished_mark(text):
    """Cut the hypothesis at the echoed ellipsis. Text after an ellipsis in the middle was
    reordered around source that has not been heard yet, so it goes too."""
    return re.split(r"…|\.\.\.", text, maxsplit=1)[0].rstrip()


class InterpretResult:
    def __init__(self, action="WAIT", spoken_text="", consumed_end=0):
        self.action = action
        self.spoken_text = spoken_text
        self.consumed_end = consumed_end


def _parse_interpret(raw: str) -> InterpretResult:
    m = re.search(r"\{.*\}", raw, re.S)
    if not m:
        return InterpretResult()
    try:
        obj = json.loads(m.group(0))
    except Exception:
        # try to salvage action/spoken_text loosely
        act = "WRITE" if "WRITE" in raw else "WAIT"
        return InterpretResult(action=act, spoken_text=raw.strip(), consumed_end=0)
    action = str(obj.get("action", "WAIT")).strip().upper()
    if "WRITE" not in action:
        return InterpretResult(action="WAIT")
    consumed = obj.get("consumed_end")
    try:
        consumed = int(consumed)
    except (TypeError, ValueError):
        consumed = 0
    return InterpretResult(action="WRITE",
                           spoken_text=str(obj.get("spoken_text", "")).strip(),
                           consumed_end=consumed)


class MtClient:
    def __init__(self, url="http://127.0.0.1:8089/v1/chat/completions", style="qwen", context=False,
                 glossary=(), keep_acronyms=True):
        self.url = url
        self.keep_acronyms = keep_acronyms  # hymt only: letter names (IBM, MIT) stay as they are
        self.glossary = glossary  # hymt only: (source term, translation) pairs, see dragoman/glossary.py
        self.context = context  # hymt only: pass the preceding source sentences as background
        self.style = style  # "qwen": instructable chat model; "hymt": Hy-MT2 fixed templates

    def translate_prefix(self, direction, H, Y, source, committed, final, max_tokens=24):
        """Full-target hypothesis for a (possibly unfinished) source, forced to start with
        `committed` (assistant prefill) so already-spoken words are never retracted."""
        p = pair(direction)
        if self.style == "hymt":
            lang = LANGS[p.target].name   # the model card: full language names, in the prompt's language
            if self.glossary:   # "data set", "BIOS TMCRF": back to the glossary's spelling, or no term is found
                source = restore(self.glossary, source, p.source)
            src = source if final else unfinished(source, p.source)
            terms = present(self.glossary, source, p.source) if self.glossary else []
            if self.keep_acronyms:
                listed = {s for s, _ in self.glossary}
                terms += [(a, a) for a in acronyms(source) if a not in listed]
            template = HYMT_TERMS if terms else HYMT_CONTEXT if self.context and H else HYMT_PLAIN
            pairs = "\n".join(f"{s} translates to {t}" for s, t in terms)
            messages = [{"role": "user", "content": template.format(ctx=H[-240:], lang=lang, src=src, pairs=pairs)}]
        else:
            system = PREFIX_SYS[p.source].format(rule=PREFIX_RULE[(p.source, final)])   # zh <-> en only
            context = f"CONTEXT: {H[-160:]} => {Y[-100:]}\n" if H else ""
            messages = [{"role": "system", "content": system},
                        {"role": "user", "content": f"{context}SRC: {source}"}]
        if committed:
            messages.append({"role": "assistant", "content": committed})
        out, _, _ = self._stream(messages, max_tokens=200 if final else max_tokens, strip=False)
        return join_prefill(committed, out.rstrip() if final else strip_unfinished_mark(out))

    def pieces(self, text):
        """`text` split into this model's tokens (as strings)."""
        req = urllib.request.Request(self.url.replace("/v1/chat/completions", "/tokenize"),
                                     data=json.dumps({"content": text, "with_pieces": True}).encode(),
                                     headers={"Content-Type": "application/json"})
        with urllib.request.urlopen(req, timeout=4) as resp:
            toks = json.load(resp)["tokens"]
        out = []
        for t in toks:  # a piece that is not valid UTF-8 on its own arrives as a byte list
            p = t["piece"]
            out.append(p if isinstance(p, str) else bytes(p).decode("utf-8", "ignore"))
        return out

    def stop_prob(self, source):
        """P(the next token is sentence-final punctuation) when the model simply continues `source`: whether a
        transcript that has gone quiet reads as a finished sentence."""
        req = urllib.request.Request(self.url.replace("/v1/chat/completions", "/completion"),
                                     data=json.dumps({"prompt": source, "n_predict": 1, "n_probs": 40, "temperature": 0,
                                                      "cache_prompt": True}).encode(),
                                     headers={"Content-Type": "application/json"})
        with urllib.request.urlopen(req, timeout=8) as resp:
            top = (json.load(resp).get("completion_probabilities") or [{}])[0].get("top_logprobs", [])
        return sum(math.exp(c["logprob"]) for c in top if c["token"].strip()[:1] in tuple(".?!。？！"))

    def _stream(self, messages, max_tokens=600, timeout=8, strip=True):
        body = {
            "model": "x",
            "messages": messages,
            "stream": True,
            "temperature": 0,
            "max_tokens": max_tokens,
            "thinking": {"type": "disabled"},
            "chat_template_kwargs": {"enable_thinking": False},
        }
        req = urllib.request.Request(self.url, data=json.dumps(body).encode(),
                                     headers={"Content-Type": "application/json"})
        t0 = time.perf_counter()
        first = None
        out = []
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            for raw in resp:
                line = raw.decode().strip()
                if not line.startswith("data:"):
                    continue
                data = line[5:].strip()
                if data == "[DONE]":
                    break
                chunk = json.loads(data)
                if "choices" not in chunk or not chunk["choices"]:
                    continue
                delta = chunk["choices"][0].get("delta", {})
                c = delta.get("content") or ""
                if c:
                    if first is None:
                        first = time.perf_counter() - t0
                    out.append(c)
        text = "".join(out)
        return (text.strip() if strip else text), first, time.perf_counter() - t0

    def interpret(self, direction, H, Y, S, force=False):
        """同传 completion contract. Returns InterpretResult."""
        sys_msg = INTERP_SYS[direction].format(
            force_hint=FORCE_HINT[direction] if force else "")
        prompt = (f"H（已表达源文）: {H[-800:]}\n"
                  f"Y（已播出译文）: {Y[-800:]}\n"
                  f"S（本轮稳定源文）: {S}\n")
        raw, ttft, total = self._stream([
            {"role": "system", "content": sys_msg},
            {"role": "user", "content": prompt},
        ])
        res = _parse_interpret(raw)
        return res

    def translate_segment(self, direction, H, Y, S):
        """Translate one clause-level segment, given recent source/target context."""
        out, _, _ = self._stream([
            {"role": "system", "content": SEGMENT_SYS[direction]},
            {"role": "user", "content": f"H: {H[-300:]}\nY: {Y[-200:]}\nS: {S}"},
        ], max_tokens=300)
        return out

    def translate(self, direction, text, max_tokens=512, timeout=60):
        prompt = PROMPT_TMPL[direction].format(text=text)
        out, ttft, total = self._stream([
            {"role": "user", "content": prompt},
        ], max_tokens=max_tokens, timeout=timeout)
        return out, ttft, total