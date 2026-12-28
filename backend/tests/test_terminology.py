import unittest

from app.nlp.terminology import Book, Glossary, audit


def glossary(*entries, source="ja", target="ru", book_id="book"):
    return Glossary.from_dict({"schema_version": 1, "book_id": book_id,
                              "source_lang": source, "target_lang": target, "entries": list(entries)})


def book(*pairs, source="ja", target="ru", book_id="book"):
    return Book.from_dict({"schema_version": 1, "book_id": book_id,
                          "source_lang": source, "target_lang": target,
                          "paragraphs": [{"id": str(i), "source": s, "translation": t}
                                         for i, (s, t) in enumerate(pairs)]})


NAME = {"id": "misaki", "kind": "name", "source_forms": ["美咲"], "preferred_target": "Мисаки",
        "accepted_forms": [], "review_forms": ["Мисакы", "Мисакиэ"]}
TERM = {"id": "device", "kind": "term", "source_forms": ["装置"], "preferred_target": "устройство",
        "accepted_forms": ["устройства", "устройством"], "review_forms": ["агрегат"]}


class TerminologyTests(unittest.TestCase):
    def test_variation_between_paragraphs_and_offsets(self):
        b = book(("😀美咲は装置を見た。", "😀Мисаки увидела устройство."),
                 ("美咲は装置を調べた。", "Мисакы осмотрела агрегат."))
        report = audit(b, glossary(NAME, TERM))
        for entry in report["entries"]:
            self.assertEqual([s["kind"] for s in entry["signals"]],
                             ["review_variant", "cross_paragraph_variation"])
            self.assertEqual(entry["signals"][-1]["paragraph_ids"], ["0", "1"])
            for p in entry["paragraphs"]:
                original = b.paragraphs[int(p["paragraph_id"])]
                for field, text in [("source_matches", original.source), ("target_matches", original.translation)]:
                    for m in p[field]:
                        self.assertEqual(text[m["start"]:m["end"]], m["text"])
        self.assertEqual(report["entries"][0]["paragraphs"][0]["source_matches"][0]["start"], 1)

    def test_approved_inflections_and_case_are_not_variation(self):
        result = audit(book(("装置。", "Устройство."), ("装置。", "Устройства."),
                            ("装置。", "Устройством.")), glossary(TERM))
        self.assertEqual(result["entries"][0]["signals"], [])

    def test_missing_evidence_and_untranslated_not_omission(self):
        result = audit(book(("美咲。", "Она."), ("美咲。", None), ("美咲。", ""),
                            ("別の人。", "Мисаки.")), glossary(NAME))["entries"][0]
        self.assertEqual([p["status"] for p in result["paragraphs"]],
                         ["no_listed_target_form", "not_evaluated", "no_listed_target_form"])
        self.assertEqual(len(result["signals"]), 2)

    def test_boundaries_and_longest_form(self):
        name = {"id": "anna", "kind": "name", "source_forms": ["Anna"], "preferred_target": "Анна"}
        full = {"id": "full", "kind": "name", "source_forms": ["Anna Smith"],
                "preferred_target": "Анна Смит"}
        result = audit(book(("Anna Smith met Annabelle.", "Анна Смит встретила Аннабель."),
                            ("Anna.", "Аннабель и Анна-Мария."), source="en"),
                       glossary(name, full, source="en"))["entries"]
        self.assertEqual([p["paragraph_id"] for p in result[0]["paragraphs"]], ["1"])
        self.assertEqual(result[0]["paragraphs"][0]["target_matches"], [])
        self.assertEqual(result[1]["signals"], [])

    def test_variants_same_paragraph_do_not_claim_cross_paragraph(self):
        result = audit(book(("美咲。美咲。", "Мисаки и Мисакы."), ("美咲。", "Она.")),
                       glossary(NAME))["entries"][0]
        self.assertNotIn("cross_paragraph_variation", [s["kind"] for s in result["signals"]])

    def test_two_review_forms_different_paragraphs(self):
        result = audit(book(("美咲。", "Мисакы."), ("美咲。", "Мисакиэ.")),
                       glossary(NAME))["entries"][0]
        self.assertEqual(result["signals"][-1]["kind"], "cross_paragraph_variation")

    def test_reject_ambiguous_duplicates_and_wrong_scope(self):
        for entries in [(NAME, NAME), (NAME, {**TERM, "source_forms": ["美咲"]}),
                        ({**NAME, "accepted_forms": ["мисаки"]},),
                        ({**NAME, "review_forms": ["Мисаки"]},),
                        ({**NAME, "source_forms": [42]},)]:
            with self.subTest(entries=entries), self.assertRaises(ValueError):
                glossary(*entries)
        with self.assertRaises(ValueError):
            audit(book(("美咲。", "Мисаки."), book_id="another"), glossary(NAME))

    def test_all_supported_language_directions(self):
        for source, target, a, b in [("ru", "en", "Москва", "Moscow"),
                                      ("en", "ja", "Moscow", "モスクワ"),
                                      ("ko", "ru", "서울", "Сеул"),
                                      ("ru", "ko", "Сеул", "서울")]:
            with self.subTest(source=source, target=target):
                e = {"id": "place", "kind": "name", "source_forms": [a], "preferred_target": b}
                self.assertEqual(audit(book((a, b), source=source, target=target),
                                       glossary(e, source=source, target=target))["entries"][0]["signals"], [])
