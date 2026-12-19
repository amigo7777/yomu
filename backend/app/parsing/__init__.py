import io
import os
import re
import tempfile

from ..nlp import get_source_module, segment_sentences

MAX_PARAGRAPH = 700  # длиннее — режем по предложениям


def _clean(s: str) -> str:
    return re.sub(r"[ \t\u3000\r\f\v]+", " ", s).strip()


def _split_long(text: str, lang: str) -> list[str]:
    if len(text) <= MAX_PARAGRAPH:
        return [text]
    parts, cur = [], ""
    joiner = get_source_module(lang).paragraph_joiner
    for segment in segment_sentences(text, lang):
        sent = segment.text
        if cur and len(cur) + len(sent) > MAX_PARAGRAPH:
            parts.append(cur)
            cur = ""
        cur += (joiner if cur else "") + sent
    if cur:
        parts.append(cur)
    return parts


def parse_txt(data: bytes, lang: str) -> list[str]:
    for enc in get_source_module(lang).txt_encodings:
        try:
            text = data.decode(enc)
            break
        except UnicodeDecodeError:
            continue
    else:
        text = data.decode("utf-8", errors="replace")
    return [_clean(l) for l in text.splitlines() if _clean(l)]


def parse_epub(data: bytes, lang: str) -> list[str]:
    from bs4 import BeautifulSoup
    from ebooklib import ITEM_DOCUMENT, epub

    with tempfile.NamedTemporaryFile(suffix=".epub", delete=False) as f:
        f.write(data)
        path = f.name
    try:
        book = epub.read_epub(path)
    finally:
        os.unlink(path)

    items = []
    for item_id, _ in book.spine:
        it = book.get_item_with_id(item_id)
        if it is not None and it.get_type() == ITEM_DOCUMENT:
            items.append(it)
    out: list[str] = []
    for it in items:
        soup = BeautifulSoup(it.get_content(), "lxml")
        for t in soup(["rt", "rp", "script", "style"]):  # убираем фуригану из самой книги
            t.decompose()
        blocks = soup.find_all(["p", "h1", "h2", "h3", "h4", "h5", "h6", "li"])
        texts = [b.get_text("") for b in blocks] if blocks else (soup.get_text("\n").splitlines())
        out.extend(_clean(t) for t in texts if _clean(t))
    return out


def parse_pdf(data: bytes, lang: str) -> list[str]:
    import fitz  # PyMuPDF

    joiner = get_source_module(lang).paragraph_joiner
    doc = fitz.open(stream=data, filetype="pdf")
    out: list[str] = []
    for page in doc:
        for b in page.get_text("blocks", sort=True):
            if b[6] != 0:  # не текстовый блок
                continue
            t = _clean(joiner.join(line.strip() for line in b[4].splitlines()))
            if t and not re.fullmatch(r"[\d\s\-–—]+", t):  # номера страниц
                out.append(t)
    if sum(len(p) for p in out) < 30:
        raise ValueError(
            "В PDF нет текстового слоя (это скан или картинки). Распознавание сканов (OCR) пока не поддерживается."
        )
    return out


def extract_paragraphs(filename: str, data: bytes, lang: str) -> list[str]:
    get_source_module(lang)  # Do not silently process a target-only language.
    ext = os.path.splitext(filename)[1].lower()
    if ext == ".txt":
        raw = parse_txt(data, lang)
    elif ext == ".epub":
        raw = parse_epub(data, lang)
    elif ext == ".pdf":
        raw = parse_pdf(data, lang)
    else:
        raise ValueError("Поддерживаются форматы: PDF, EPUB, TXT")
    out: list[str] = []
    for p in raw:
        out.extend(_split_long(p, lang))
    if not out:
        raise ValueError("В файле не найден текст")
    return out
