import re

_END = {"ja": "。！？!?", "ko": ".!?。"}
_CLOSE = "」』）)”\"’"


def split_sentences(text: str, lang: str) -> list[str]:
    ends = re.escape(_END.get(lang, ".!?。"))
    close = re.escape(_CLOSE)
    pattern = re.compile(rf"[^{ends}\n]*[{ends}]+[{close}]*|[^{ends}\n]+")
    return [m.group().strip() for m in pattern.finditer(text) if m.group().strip()]
