"""Translation models tried against the product's Hy-MT2 (2026-12-14). Bench only: `simbench.py --mt-style <name>`.

Each one keeps the product's contract (`MtClient.translate_prefix`: a full hypothesis for a possibly
unfinished source, forced to start with what was already spoken) and speaks its own prompt template.
"""
from dragoman.langs import LANGS, pair
from dragoman.mt_client import MtClient, join_prefill, strip_unfinished_mark, unfinished

ZH_NAMES = {"zh": "中文", "en": "英语", "es": "西班牙语"}


class TemplateMt(MtClient):
    """A translation-only chat model with one fixed user message. It cannot be told that the source
    is unfinished, so it gets Hy-MT2's treatment: a trailing ellipsis, cut from the reply."""

    def __init__(self, url, template, names=None, system=None, rules=None, mark=None):
        super().__init__(url)
        self.template, self.names, self.system = template, names, system
        self.rules = rules   # {final: instruction}, for a model that takes one: then no ellipsis
        self.mark = not rules if mark is None else mark   # the ellipsis as well as the instruction

    def name(self, code):
        return self.names[code] if self.names else LANGS[code].name

    def translate_prefix(self, direction, H, Y, source, committed, final, max_tokens=24):
        p = pair(direction)
        src = unfinished(source, p.source) if self.mark and not final else source
        messages = [{"role": "system", "content": self.system}] if self.system else []
        messages.append({"role": "user", "content": self.template.format(
            src=src, source=self.name(p.source), target=self.name(p.target), source_code=p.source, target_code=p.target,
            rule=self.rules[final] if self.rules else "")})
        if committed:
            messages.append({"role": "assistant", "content": committed})
        out, _, _ = self._stream(messages, max_tokens=200 if final else max_tokens, strip=False)
        return join_prefill(committed, out.rstrip() if final else strip_unfinished_mark(out))


STREAMREVISE = ("【背景信息】\n这是实时语音字幕翻译：结合上下文与上一版译文，尽量沿用仍然正确的前缀；进行中可输出半句且不猜后文，"
                "本句结束时补全结尾。\n\n{context}{previous}状态：{state}\n\n请结合背景信息将以下文本翻译为{target}，"
                "注意只需要输出翻译后的结果，不要额外解释。\n\n【待翻译文本】\n{src}")
STREAMREVISE_WHOLE = "将以下文本翻译为{target}，注意只需要输出翻译后的结果，不要额外解释：\n\n{src}"


class StreamRevise(MtClient):
    """febilly/Hy-MT3-1.8B-StreamRevise: trained to be told the utterance's state and shown its own
    previous translation, instead of being given an ellipsis. The spoken part is still forced as the
    reply's beginning, so nothing said is taken back."""

    def __init__(self, url):
        super().__init__(url)
        self.last = ("", "")   # the previous call's source and hypothesis, while the utterance goes on

    def translate_prefix(self, direction, H, Y, source, committed, final, max_tokens=24):
        p = pair(direction)
        same = bool(self.last[0]) and source.startswith(self.last[0][:12])
        if final and not same and not H:   # one whole sentence, nothing before it: the card's standalone form
            prompt = STREAMREVISE_WHOLE.format(target=ZH_NAMES[p.target], src=source)
        else:
            earlier = [s for s in H[-240:].splitlines() if s.strip()][-2:]
            prompt = STREAMREVISE.format(
                context="前文上下文：\n" + "\n".join(earlier) + "\n\n" if earlier else "",
                previous=f"上一版译文：\n{self.last[1]}\n\n" if same and self.last[1] else "",
                state="本句结束" if final else "进行中", target=ZH_NAMES[p.target], src=source)
        messages = [{"role": "user", "content": prompt}]
        if committed:
            messages.append({"role": "assistant", "content": committed})
        out, _, _ = self._stream(messages, max_tokens=200 if final else max_tokens, strip=False)
        hyp = join_prefill(committed, out.rstrip())
        self.last = ("", "") if final else (source, hyp)
        return hyp


INSTRUCTED = ("You are a simultaneous interpreter, {source} to {target}. The user sends what the speaker has said so far "
              "in the current sentence; reply with its {target} translation and nothing else, on one line. {rule}"
              "Keep numbers, negations and names. The text comes from speech recognition: where a word is plainly a "
              "mishearing, translate what was meant.")
INSTRUCTED_RULE = {False: "The sentence is unfinished: translate only what is there, never guess ahead, no closing punctuation. ",
                   True: ""}


class Instructed(MtClient):
    """A general chat model that can be told the source is unfinished. MtClient's "qwen" style shows the model
    its own earlier output as "CONTEXT: source => translation" above "SRC:"; Gemma 4 E4B carried that pattern
    on after the forced beginning ("…\nSRC: The presence of…") in 15 of 30 utterances. Here the user turn is the
    source alone and the reply is cut at the first line break."""

    def translate_prefix(self, direction, H, Y, source, committed, final, max_tokens=24):
        p = pair(direction)
        messages = [{"role": "system", "content": INSTRUCTED.format(source=LANGS[p.source].name, target=LANGS[p.target].name,
                                                                   rule=INSTRUCTED_RULE[final])},
                    {"role": "user", "content": source}]
        if committed:
            messages.append({"role": "assistant", "content": committed})
        out, _, _ = self._stream(messages, max_tokens=200 if final else max_tokens, strip=False)
        hyp = join_prefill(committed, out)
        return hyp[:len(committed)] + hyp[len(committed):].split("\n")[0].rstrip()


# google/translategemma: the wording of the chat template embedded in the GGUF. That template only accepts
# structured content, so the server runs with a plain Gemma template and gets the text spelled out.
TRANSLATEGEMMA = ("You are a professional {source} ({source_code}) to {target} ({target_code}) translator. Your goal is to "
                  "accurately convey the meaning and nuances of the original {source} text while adhering to {target} "
                  "grammar, vocabulary, and cultural sensitivities.\nProduce only the {target} translation, without any "
                  "additional explanations or commentary. Please translate the following {source} text into {target}:"
                  "\n\n\n{src}")

# IndexTeam/Index-Translate-*: the GGUF card's plain form
INDEX = "请将以下文本翻译为{target}，直接输出翻译结果，不要进行任何解释。\n\n{src}"
INDEX_EN = "Translate the following text into {target}. Output the translation directly, without any explanation:\n\n{src}"
# the same family's constrained form (docs/prompts.md, "instTrans"): numbered hard and soft constraints after the source
INDEX_INST = "请将以下{source}文本翻译成{target}，并且严格遵循所有约束要求。\n\n【源文】\n{src}\n\n【约束要求】\n{rule}\n\n只输出译文，不要有任何额外说明。"
INDEX_INST_RULES = {False: "1. 【硬性要求】源文是实时语音识别的结果，这句话还没有说完：只翻译已有的部分，不要猜测或补全后面的内容，译文结尾不要加句号。\n"
                           "2. 【注意】个别词可能是语音识别的同音错误，按上下文的原意翻译。",
                    True: "1. 【注意】源文是语音识别的结果，个别词可能是同音错误，按上下文的原意翻译。"}
# WPS-Qingqiu/Qingqiu-MT-9B: the card's form; it is trained to follow the instruction block
QINGQIU = ("Translate the following {source} text into {target}. Strictly follow the instruction below. Output only the "
           "translation.\n\ninstruction:\n{rule}\n\ntext:\n{src}")
QINGQIU_RULES = {False: "The text is live speech and the sentence is unfinished: translate only what is there, do not guess "
                        "how it continues, no closing punctuation. Output only the translation.",
                 True: "The text is a transcript of live speech. Output only the translation."}

TEMPLATES = {
    "tgemma": dict(template=TRANSLATEGEMMA),
    "index": dict(template=INDEX, names=ZH_NAMES),
    "index-en": dict(template=INDEX_EN),
    "index-inst": dict(template=INDEX_INST, names=ZH_NAMES, rules=INDEX_INST_RULES),
    "index-inst-mark": dict(template=INDEX_INST, names=ZH_NAMES, rules=INDEX_INST_RULES, mark=True),
    "qingqiu": dict(template=QINGQIU, names={"zh": "Simplified Chinese", "en": "English"}, rules=QINGQIU_RULES),
}
STYLES = ["streamrevise", "instructed"] + list(TEMPLATES)


def make(style, url):
    return (StreamRevise(url) if style == "streamrevise" else Instructed(url) if style == "instructed"
            else TemplateMt(url, **TEMPLATES[style]))
