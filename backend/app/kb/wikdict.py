"""Streaming, versioned importer for WikDict's bilingual TEI P5 (no-infl) files."""
from collections.abc import Iterator
from pathlib import Path

from lxml import etree
from sqlalchemy import insert, select, update
from sqlalchemy.orm import Session

from .lexicon_import import DatasetInput, GlossInput, LexemeInput, SenseInput
from .lexicon_models import DictionaryDataset, DictionaryGloss, DictionaryLexeme, DictionarySense

PAIRS = {"en-ru": ("en", "ru", "eng-rus"), "ru-en": ("ru", "en", "rus-eng")}
BASE_URL = "https://download.wikdict.com/dictionaries/tei/no-infl/"
LICENSE_URL = "https://creativecommons.org/licenses/by-sa/4.0/"
NS = {"t": "http://www.tei-c.org/ns/1.0"}
XML_LANG = "{http://www.w3.org/XML/1998/namespace}lang"


def tag(name):
    return "{" + NS["t"] + "}" + name


def content(node):
    if node is None:
        return ""
    return " ".join("".join(node.itertext()).split())


def find(node, path):
    return node.find(path, namespaces=NS)


def findall(node, path):
    return node.findall(path, namespaces=NS)


def metadata(header, pair):
    _, _, filename = PAIRS[pair]
    desc = find(header, "t:fileDesc")
    if desc is None:
        raise ValueError("Missing TEI fileDesc")
    availability = find(desc, "t:publicationStmt/t:availability")
    if availability is None or not any(
        ref.get("target") in {LICENSE_URL, LICENSE_URL + "legalcode"}
        for ref in findall(availability, ".//t:ref")
    ):
        raise ValueError("Expected declared CC BY-SA 4.0 license in publication statement")
    credits = [content(p) for p in findall(availability, "t:p")]
    credits += [content(p) for p in findall(desc, "t:sourceDesc/t:p")]
    return DatasetInput(
        key="wikdict-" + pair,
        version=content(find(desc, "t:editionStmt/t:edition")),
        title=content(find(desc, "t:titleStmt/t:title")),
        source_url=BASE_URL + filename + ".tei",
        license_name="CC BY-SA 4.0",
        license_url=LICENSE_URL,
        attribution=" ".join(credits) + " Yomu: imported into normalized lexical records; whitespace normalized.",
    )


def parse_entry(entry, source, target, ordinal):
    orths = findall(entry, "t:form/t:orth")
    if len(orths) != 1:
        raise ValueError(f"Entry {ordinal}: expected one headword")
    head = content(orths[0])
    pos = content(find(entry, "t:gramGrp/t:pos")) or None
    senses = []
    # Each source sense with translations yields a distinct record. Nested
    # source definitions are notes, not additional translations.
    for sense in findall(entry, ".//t:sense"):
        glosses = []
        for cit in findall(sense, "t:cit"):
            if cit.get("type") != "trans":
                continue
            if cit.get(XML_LANG) != target:
                raise ValueError(f"Entry {ordinal}: unexpected translation language")
            for quote in findall(cit, "t:quote"):
                glosses.append(GlossInput(lang=target, text=content(quote)))
        if glosses:
            notes = [content(d) for d in findall(sense, "t:def")]
            for child in findall(sense, "t:sense"):
                if not findall(child, "t:cit[@type='trans']"):
                    notes.extend(content(d) for d in findall(child, "t:def"))
            senses.append(SenseInput(pos=content(find(sense, "t:gramGrp/t:pos")) or pos,
                                     note=" | ".join(dict.fromkeys(n for n in notes if n)) or None,
                                     glosses=glosses))
    if not senses:
        return None
    return LexemeInput(external_id=f"entry-{ordinal:08d}", lang=source, headword=head, senses=senses)


def read_wikdict(path: Path, pair: str) -> Iterator[DatasetInput | LexemeInput | None]:
    """Yield metadata then entries (None = no translations). Never resolve entities or load DTDs.

    Revision-local ordinal IDs are not Wiktionary IDs or cross-release links.
    Exhaust the iterator even if all rows were already processed: late XML
    errors must invalidate the entire snapshot.
    """
    source, target, _ = PAIRS[pair]
    header_seen = body_seen = False
    ordinal = 0
    with path.open("rb") as stream:
        context = etree.iterparse(stream, events=("start", "end"), load_dtd=False,
                                  no_network=True, resolve_entities=False, huge_tree=False)
        for event, node in context:
            if event == "start":
                if node.getparent() is None:
                    if node.tag != tag("TEI"):
                        raise ValueError("Expected TEI P5 document")
                    dtd = node.getroottree().docinfo.internalDTD
                    if dtd is not None and dtd.entities():
                        raise ValueError("XML entity declarations are not supported")
                if node.tag == tag("body"):
                    if not header_seen or body_seen or node.get(XML_LANG) != source:
                        raise ValueError("Unexpected/missing source language or TEI body")
                    body_seen = True
                continue
            if isinstance(node, etree._Entity):
                raise ValueError("XML entities are not supported")
            if node.tag == tag("teiHeader"):
                if header_seen or body_seen:
                    raise ValueError("Unexpected TEI header")
                header_seen = True
                yield metadata(node, pair)
            elif node.tag == tag("entry"):
                if not body_seen or node.getparent().tag != tag("body"):
                    raise ValueError("Expected entries inside TEI body")
                ordinal += 1
                yield parse_entry(node, source, target, ordinal)
                # Release completed entries rather than retaining the corpus.
                node.clear()
                while node.getprevious() is not None:
                    del node.getparent()[0]
        if not header_seen or not body_seen or ordinal == 0:
            raise ValueError("Missing TEI header, body or entries")


def _batch(db, dataset_id, entries):
    lexemes = db.execute(insert(DictionaryLexeme).returning(DictionaryLexeme.id, DictionaryLexeme.external_id),
                         [dict(dataset_id=dataset_id, **e.model_dump(exclude={"senses"})) for e in entries])
    ids = {external: lexeme_id for lexeme_id, external in lexemes}
    senses = [dict(lexeme_id=ids[e.external_id], position=position, pos=s.pos, note=s.note)
              for e in entries for position, s in enumerate(e.senses)]
    returned = db.execute(insert(DictionarySense).returning(DictionarySense.id, DictionarySense.lexeme_id,
                                                            DictionarySense.position), senses)
    sense_ids = {(lexeme_id, position): sid for sid, lexeme_id, position in returned}
    glosses = [dict(sense_id=sense_ids[ids[e.external_id], i], position=j, lang=g.lang, text=g.text)
               for e in entries for i, s in enumerate(e.senses) for j, g in enumerate(s.glosses)]
    db.execute(insert(DictionaryGloss), glosses)


def import_wikdict(path: Path, pair: str, db: Session | None = None, *,
                   replace_active: bool = False, batch_size: int = 500) -> dict:
    """Validate (db=None) or import within the caller's single transaction."""
    if not 1 <= batch_size <= 1000:
        raise ValueError("Invalid batch size")
    rows = read_wikdict(path, pair)
    meta = next(rows)
    assert isinstance(meta, DatasetInput)
    counts = dict(dataset=meta.key, version=meta.version, source_entries=0,
                  lexemes=0, senses=0, glosses=0, skipped_no_translations=0)
    dataset = None
    if db is not None:
        existing = db.scalars(select(DictionaryDataset).where(DictionaryDataset.key == meta.key)).all()
        if any(r.version == meta.version for r in existing):
            raise ValueError("Dataset revision already exists")
        if any(r.enabled for r in existing) and not replace_active:
            raise ValueError("An active revision already exists; use --replace-active to replace it")
        dataset = DictionaryDataset(**meta.model_dump(mode="json"))
        db.add(dataset)
        db.flush()
    pending = []
    for entry in rows:
        counts["source_entries"] += 1
        if entry is None:
            counts["skipped_no_translations"] += 1
            continue
        counts["lexemes"] += 1
        counts["senses"] += len(entry.senses)
        counts["glosses"] += sum(len(s.glosses) for s in entry.senses)
        if dataset is not None:
            pending.append(entry)
            if len(pending) >= batch_size:
                _batch(db, dataset.id, pending)
                pending.clear()
    if not counts["lexemes"]:
        raise ValueError("No translated entries in source")
    if dataset is not None:
        if pending:
            _batch(db, dataset.id, pending)
        if replace_active:
            db.execute(update(DictionaryDataset).where(DictionaryDataset.key == meta.key,
                                                       DictionaryDataset.id != dataset.id)
                       .values(enabled=False))
    return counts
