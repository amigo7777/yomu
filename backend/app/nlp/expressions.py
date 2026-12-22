"""Conservative phrase candidates from a small, extensible Yomu reference lexicon.

No model calls, fuzzy substring search, dictionary mutation or claim that an
idiom is actually used figuratively. Offsets refer to the unmodified text.
"""
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Literal

from .languages import segment_sentences
from .wsd.context import word_occurrences

Kind = Literal["idiom", "collocation", "phrasal_verb"]
VERSION = "1"


@dataclass(frozen=True)
class Atom:
    forms: tuple[str, ...]
    field: Literal["l", "s"]
    pos: tuple[str, ...] = ()

    def matches(self, token: dict) -> bool:
        value = token.get(self.field)
        return (isinstance(value, str) and value.casefold() in self.forms
                and (not self.pos or token.get("p") in self.pos))


def L(*forms: str, pos: tuple[str, ...] = ()) -> Atom:
    return Atom(tuple(f.casefold() for f in forms), "l", pos)


def S(*forms: str, pos: tuple[str, ...] = ()) -> Atom:
    return Atom(tuple(f.casefold() for f in forms), "s", pos)


@dataclass(frozen=True)
class Entry:
    id: str
    lang: str
    canonical: str
    kind: Kind
    glosses: dict[str, str]
    patterns: tuple[tuple[Atom, ...], ...]


@dataclass(frozen=True)
class ExpressionMatch:
    id: str
    source_lang: str
    canonical: str
    surface: str
    start: int
    end: int
    kind: Kind
    gloss_lang: str
    gloss: str
    status: Literal["candidate"] = "candidate"
    source: Literal["yomu_expression_lexicon"] = "yomu_expression_lexicon"
    version: str = VERSION


def _entry(id: str, lang: str, canonical: str, kind: Kind, glosses: dict[str, str],
           *patterns: tuple[Atom, ...]) -> Entry:
    return Entry(id, lang, canonical, kind, glosses, patterns)


_JV = ("動詞",)
_KV = ("VV",)
_KA = ("VA",)
_EV = ("VERB",)
_RV = ("VERB", "INFN", "GRND", "PRTF", "PRTS")

# Original short teaching glosses and patterns, not imported corpus examples.
# POS guards on variable heads and explicit particles/fixed forms prevent a
# simple sequence of matching substrings from becoming a dictionary candidate.
ENTRIES = (
    _entry("ja-careful", "ja", "気をつける", "collocation",
           {"ru": "быть осторожным; беречься", "en": "be careful; watch out"},
           (S("気"), S("を", pos=("助詞",)), L("つける", "付ける", pos=_JV))),
    _entry("ja-wash-feet", "ja", "足を洗う", "idiom",
           {"ru": "завязать с прежней (обычно дурной) деятельностью", "en": "give up a disreputable way of life"},
           (S("足"), S("を", pos=("助詞",)), L("洗う", pos=_JV))),
    _entry("ja-angry", "ja", "腹が立つ", "idiom",
           {"ru": "рассердиться; разозлиться", "en": "get angry; be annoyed"},
           (S("腹"), S("が", pos=("助詞",)), L("立つ", pos=_JV))),
    _entry("ja-help", "ja", "手を貸す", "idiom",
           {"ru": "помочь; оказать помощь", "en": "lend a hand; help"},
           (S("手"), S("を", pos=("助詞",)), L("貸す", pos=_JV))),
    _entry("ja-skim", "ja", "目を通す", "idiom",
           {"ru": "просмотреть; бегло прочитать", "en": "look over; skim through"},
           (S("目"), S("を", pos=("助詞",)), L("通す", pos=_JV))),
    _entry("ja-listen", "ja", "耳を傾ける", "idiom",
           {"ru": "внимательно слушать; прислушиваться", "en": "listen attentively; lend an ear"},
           (S("耳"), S("を", pos=("助詞",)), L("傾ける", pos=_JV))),
    _entry("ko-many-friends", "ko", "발이 넓다", "idiom",
           {"ru": "иметь широкий круг знакомств", "en": "be well connected; know many people"},
           (S("발이", pos=("NNG",)), L("넓다", pos=_KA))),
    _entry("ko-high-standards", "ko", "눈이 높다", "idiom",
           {"ru": "иметь высокие требования; быть разборчивым", "en": "have high standards; be picky"},
           (S("눈이", pos=("NNG",)), L("높다", pos=_KA))),
    _entry("ko-keep-secret", "ko", "입이 무겁다", "idiom",
           {"ru": "уметь хранить тайну; быть неразговорчивым", "en": "be discreet; keep secrets"},
           (S("입이", pos=("NNG",)), L("무겁다", pos=_KA))),
    _entry("ko-generous", "ko", "손이 크다", "idiom",
           {"ru": "быть щедрым; делать всё с размахом", "en": "be generous; do things on a grand scale"},
           (S("손이", pos=("NNG",)), L("크다", pos=_KA))),
    _entry("ko-decide", "ko", "마음을 먹다", "idiom",
           {"ru": "решиться; принять решение", "en": "make up one's mind; resolve to do something"},
           (S("마음을", pos=("NNG",)), L("먹다", pos=_KV))),
    _entry("ko-listen", "ko", "귀를 기울이다", "idiom",
           {"ru": "прислушиваться; внимательно слушать", "en": "listen attentively; pay attention"},
           (S("귀를", pos=("NNG",)), L("기울이다", pos=_KV))),
    _entry("en-give-up", "en", "give up", "phrasal_verb",
           {"ru": "сдаться; отказаться; бросить", "ja": "諦める・やめる"},
           (L("give", pos=_EV), S("up")),
           (L("give", pos=_EV), S("it", pos=("PRON",)), S("up"))),
    _entry("en-break-ice", "en", "break the ice", "idiom",
           {"ru": "разрядить обстановку; начать непринуждённое общение", "ja": "場を和ませる・打ち解けるきっかけを作る"},
           (L("break", pos=_EV), S("the", pos=("DET",)), S("ice", pos=("NOUN",)))),
    _entry("en-take-care", "en", "take care of", "collocation",
           {"ru": "заботиться о; позаботиться о", "ja": "世話をする・面倒を見る"},
           (L("take", pos=_EV), S("care", pos=("NOUN",)), S("of"))),
    _entry("en-look-after", "en", "look after", "phrasal_verb",
           {"ru": "присматривать за; заботиться о", "ja": "世話をする・見守る"},
           (L("look", pos=_EV), S("after"))),
    _entry("en-attention", "en", "pay attention", "collocation",
           {"ru": "обращать внимание", "ja": "注意を払う"},
           (L("pay", pos=_EV), S("attention", pos=("NOUN",))),
           (L("pay", pos=_EV), S("attention", pos=("NOUN",)), S("to"))),
    _entry("en-run-out", "en", "run out of", "phrasal_verb",
           {"ru": "исчерпать запас; остаться без чего-либо", "ja": "使い果たす・なくなる"},
           (L("run", pos=_EV), S("out"), S("of"))),
    _entry("en-unwell", "en", "under the weather", "idiom",
           {"ru": "плохо себя чувствовать; прихварывать", "ja": "体調が悪い"},
           (S("under"), S("the", pos=("DET",)), S("weather", pos=("NOUN",)))),
    _entry("ru-careless", "ru", "спустя рукава", "idiom",
           {"en": "carelessly; half-heartedly", "ja": "手を抜いて・いい加減に", "ko": "대충; 성의 없이"},
           (S("спустя"), S("рукава", pos=("NOUN",)))),
    _entry("ru-keep-quiet", "ru", "держать язык за зубами", "idiom",
           {"en": "keep quiet; keep a secret", "ja": "口をつぐむ・秘密を守る", "ko": "입을 다물다; 비밀을 지키다"},
           (L("держать", pos=_RV), S("язык"), S("за"), S("зубами"))),
    _entry("ru-idle", "ru", "бить баклуши", "idiom",
           {"en": "idle away; do nothing", "ja": "怠ける・何もしない", "ko": "빈둥거리다; 아무 일도 하지 않다"},
           (L("бить", pos=_RV), S("баклуши"))),
    _entry("ru-mislead", "ru", "водить за нос", "idiom",
           {"en": "lead someone on; deceive", "ja": "人をだます・うまく言いくるめる", "ko": "속이다; 기만하다"},
           (L("водить", pos=_RV), S("за"), S("нос")),
           (L("водить", pos=_RV), S("меня", "тебя", "его", "её", "ее", "нас", "вас", "их", "кого-то"), S("за"), S("нос"))),
    _entry("ru-discouraged", "ru", "вешать нос", "idiom",
           {"en": "lose heart; get discouraged", "ja": "落ち込む・気を落とす", "ko": "낙담하다; 풀이 죽다"},
           (L("вешать", "повесить", pos=_RV), S("нос"))),
    _entry("ru-composure", "ru", "брать себя в руки", "idiom",
           {"en": "pull oneself together; regain composure", "ja": "気を取り直す・自分を落ち着かせる", "ko": "마음을 다잡다; 정신을 차리다"},
           (L("брать", "взять", pos=_RV), S("себя"), S("в"), S("руки"))),
)

_BY_LANG = {lang: tuple(e for e in ENTRIES if e.lang == lang) for lang in ("ja", "ko", "en", "ru")}


def _allowed_gap(text: str) -> bool:
    # Contiguous tokens or horizontal whitespace. Never jump across punctuation,
    # symbols, unrecognized script, or a newline/paragraph boundary.
    return all(c.isspace() and c not in "\r\n\v\f\x85\u2028\u2029" for c in text)


def recognize(lang: str, text: str, tokens: Sequence[dict], target: str,
              selection: tuple[int, int] | None = None) -> list[ExpressionMatch]:
    """Longest non-overlapping matches within one sentence. Every match is a candidate.

    A selection may contain the expression or be wholly contained in it.
    All source offsets use Unicode code points; no substring find or text mutation.
    """
    entries = [e for e in _BY_LANG.get(lang, ()) if target in e.glosses]
    if not entries:
        return []
    words = word_occurrences(text, tokens)
    if selection is not None and not 0 <= selection[0] < selection[1] <= len(text):
        raise ValueError("Invalid expression selection")
    sentences = segment_sentences(text, lang)
    candidates = []
    # Advance sentence pointer once; never join tokens across sentence boundaries.
    sentence_index = 0
    for i, first in enumerate(words):
        while sentence_index < len(sentences) and sentences[sentence_index].end <= first.start:
            sentence_index += 1
        if sentence_index == len(sentences):
            break
        sentence = sentences[sentence_index]
        if first.start < sentence.start:
            continue
        for e in entries:
            for pattern in e.patterns:
                stop = i + len(pattern)
                if stop > len(words) or words[stop-1].end > sentence.end:
                    continue
                chunk = words[i:stop]
                if not all(atom.matches(word.token) for atom, word in zip(pattern, chunk)):
                    continue
                if not all(_allowed_gap(text[a.end:b.start]) for a, b in zip(chunk, chunk[1:])):
                    continue
                start, end = first.start, chunk[-1].end
                candidates.append((i, stop, ExpressionMatch(
                    e.id, lang, e.canonical, text[start:end], start, end, e.kind, target, e.glosses[target])))
    # Prefer the longer registered pattern when spans overlap. Do not silently
    # fabricate a combined sense or use the ordering as a confidence score.
    occupied = set()
    result = []
    for i, stop, match in sorted(candidates, key=lambda x: (x[0]-x[1], x[0], x[2].id)):
        indices = set(range(i, stop))
        if occupied & indices:
            continue
        occupied.update(indices)
        if selection is None or (
                match.start <= selection[0] < selection[1] <= match.end
                or selection[0] <= match.start < match.end <= selection[1]):
            result.append(match)
    return sorted(result, key=lambda m: (m.start, m.end, m.id))
