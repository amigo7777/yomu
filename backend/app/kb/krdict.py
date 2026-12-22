"""Offline import of the official KRDict LMF XML ZIP (text only).

Each Korean dictionary word retains the official entry ID and its explicitly
paired Russian/English sense equivalents. Phrases/proverbs and grammar
expressions are deferred to phrase recognition; no audio or example scraping.
"""
from collections.abc import Iterator
from datetime import datetime
from pathlib import Path
from zipfile import ZipFile

from lxml import etree
from sqlalchemy.orm import Session

from .bulk_import import SkipEntry, import_lexical_rows
from .lexicon_import import DatasetInput, GlossInput, LexemeInput, SenseInput

SOURCE_URL = "https://krdict.korean.go.kr/download/downloadPopup"
POLICY_URL = "https://krdict.korean.go.kr/eng/kboardPolicy/copyRightTermsInfo?nation=eng"
LANGUAGES = {"러시아어": "ru", "영어": "en"}
MAX_ARCHIVE_BYTES = 1_000_000_000
_MISSING_EQUIVALENTS = {"-", "–", "—", "(нет эквивалента)", "(no equivalent expression)"}


def feat(node, key):
    if node is None:
        return ""
    return next((" ".join(f.get("val", "").split()) for f in node.findall("feat")
                 if f.get("att") == key), "")


def _metadata(node):
    if "국립국어원" not in feat(node, "label") or feat(node, "languageCoding") != "ISO 639-3":
        raise ValueError("Expected KRDict National Institute of Korean Language export")
    version = datetime.strptime(feat(node, "creationDate"), "%Y/%m/%d %H:%M:%S").date().isoformat()
    return DatasetInput(
        key="krdict-ko", version=version, title="Korean Basic Dictionary (KRDict)",
        source_url=SOURCE_URL, license_name="CC BY-SA (KRDict text copyright policy)",
        license_url=POLICY_URL,
        attribution="National Institute of Korean Language (국립국어원), Korean Basic Dictionary. "
                    "https://krdict.korean.go.kr/ — source text; see the linked copyright policy. "
                    "Yomu: imported Korean headwords, parts of speech and explicitly linked Russian/English "
                    "text equivalents; no multimedia. Whitespace normalized.",
    )


def parse_entry(node):
    if feat(node, "lexicalUnit") != "단어":
        return SkipEntry("non_words")
    entry_id = node.get("val", "")
    if node.get("att") != "id" or not entry_id.isdecimal():
        raise ValueError("Invalid KRDict word ID")
    headword = feat(node.find("Lemma"), "writtenForm")
    pos = feat(node, "partOfSpeech") or None
    level = feat(node, "vocabularyLevel")
    pronunciations = list(dict.fromkeys(feat(form, "pronunciation") for form in node.findall("WordForm")
                                       if feat(form, "type") == "발음" and feat(form, "pronunciation")))
    senses = []
    for sense in node.findall("Sense"):
        glosses = []
        seen = set()
        for equivalent in sense.findall("Equivalent"):
            lang = LANGUAGES.get(feat(equivalent, "language"))
            value = feat(equivalent, "lemma")
            # A translated definition is not a lexical equivalent. No English
            # pivot and no generated translations in a dictionary record.
            if not lang or not value or value.casefold() in _MISSING_EQUIVALENTS or (lang, value) in seen:
                continue
            seen.add((lang, value))
            glosses.append(GlossInput(lang=lang, text=value))
        if glosses:
            note = " | ".join(x for x in (
                "KRDict sense " + sense.get("val", "") if sense.get("val") else "",
                "KRDict vocabulary level: " + level if level else "",
                feat(sense, "definition"),
            ) if x)
            senses.append(SenseInput(pos=pos, note=note or None, glosses=glosses))
    if not senses:
        return None
    # KRDict's beginner/intermediate/advanced vocabulary bands are NOT TOPIK
    # exam levels. Preserve them in the notes, not the existing level field.
    return LexemeInput(external_id=entry_id, lang="ko", headword=headword,
                       reading=" / ".join(pronunciations) or None, senses=senses)


def read_krdict(path: Path) -> Iterator[DatasetInput | LexemeInput | None | SkipEntry]:
    """Read each member in place (never extract files or fetch remote DTDs)."""
    version = None
    with ZipFile(path) as archive:
        members = [x for x in archive.infolist() if not x.is_dir()]
        if (not members or len(members) > 100 or
                sum(m.file_size for m in members) > MAX_ARCHIVE_BYTES or
                any(not x.filename.lower().endswith(".xml") for x in members) or
                len({x.filename for x in members}) != len(members)):
            raise ValueError("Expected a bounded KRDict XML archive")
        for member in members:
            header_seen = lexicon_seen = language_seen = False
            count = 0
            with archive.open(member) as stream:
                events = etree.iterparse(stream, events=("start", "end"), load_dtd=False,
                                         no_network=True, resolve_entities=False, huge_tree=False)
                for event, node in events:
                    parent = node.getparent()
                    if event == "start":
                        if parent is None:
                            if node.tag != "LexicalResource" or node.get("dtdVersion") != "16":
                                raise ValueError("Expected KRDict LMF revision 16")
                            dtd = node.getroottree().docinfo.internalDTD
                            if dtd is not None and dtd.entities():
                                raise ValueError("XML entity declarations are not supported")
                        if node.tag == "Lexicon":
                            if not header_seen or lexicon_seen or parent.tag != "LexicalResource":
                                raise ValueError("Unexpected KRDict Lexicon")
                            lexicon_seen = True
                        continue
                    if node.tag == "GlobalInformation":
                        if header_seen or lexicon_seen or parent.tag != "LexicalResource":
                            raise ValueError("Unexpected KRDict header")
                        header_seen = True
                        meta = _metadata(node)
                        if version is None:
                            version = meta.version
                            yield meta
                        elif version != meta.version:
                            raise ValueError("Mixed KRDict archive editions")
                    elif node.tag == "feat" and parent is not None and parent.tag == "Lexicon":
                        if node.get("att") == "language":
                            if language_seen or node.get("val") != "kor":
                                raise ValueError("Unexpected KRDict source language")
                            language_seen = True
                    elif node.tag == "LexicalEntry":
                        if not language_seen or parent.tag != "Lexicon":
                            raise ValueError("Expected Korean lexical entry inside Lexicon")
                        count += 1
                        yield parse_entry(node)
                        node.clear()
                        while node.getprevious() is not None:
                            del node.getparent()[0]
                if not header_seen or not lexicon_seen or not language_seen or not count:
                    raise ValueError("Incomplete KRDict XML member")


def import_krdict(path: Path, db: Session | None = None, *, replace_active: bool = False,
                  batch_size: int = 500) -> dict:
    return import_lexical_rows(read_krdict(path), db, replace_active=replace_active,
                               batch_size=batch_size)
