"""Russian grammar recognition exercises actual pymorphy3 output."""
import unittest
from unittest.mock import patch

from app import nlp
from app.nlp import ru
from app.nlp.ru_grammar import recognize


class RussianGrammarTests(unittest.TestCase):
    def patterns(self, text):
        result = recognize(nlp.analyze("ru", text))
        keys = [(p["start"], p["end"], p["id"]) for p in result]
        self.assertEqual(keys, sorted(set(keys)))
        for p in result:
            self.assertEqual(text[p["start"]:p["end"]], p["surface"])
            self.assertEqual(p["status"], "candidate")
            self.assertTrue(p["pattern"] and p["meaning"])
        return result

    def assert_pattern(self, text, kind, surface, meaning=None):
        patterns = [p for p in self.patterns(text) if p["id"] == kind and p["surface"] == surface]
        self.assertTrue(patterns, (text, kind, self.patterns(text)))
        if meaning:
            self.assertIn(meaning, patterns[0]["meaning"])
        return patterns[0]

    def assert_absent(self, text, kind):
        self.assertNotIn(kind, [p["id"] for p in self.patterns(text)])

    def test_primary_structured_morphology_and_bounded_alternatives(self):
        tok = ru.analyze("интересную")[0]
        self.assertEqual(tok["m"][0]["features"]["case"], "accs")
        self.assertEqual(tok["m"][0]["features"]["gender"], "femn")
        self.assertEqual(tok["m"][0]["features"]["number"], "sing")
        for token in ru.analyze("Большой стол. Мы читаем книги."):
            if token["t"] == "w":
                part = token["m"][0]
                self.assertLessEqual(len(part.get("alternatives", [])), 7)
        # Homography does not overwrite the primary dictionary parse.
        reads = ru.analyze("читаем")[0]
        self.assertTrue(any(x["p"] == "VERB" and x["l"] == "читать"
                            for x in [reads["m"][0], *reads["m"][0].get("alternatives", [])]))

    def test_adjectives_singular_plural_case_ambiguity(self):
        self.assert_pattern("Дети читали интересную книгу.", "ru_adjective_agreement", "интересную книгу", "винительный падеж")
        self.assert_pattern("Новые книги.", "ru_adjective_agreement", "Новые книги", "множественное число")
        self.assert_pattern("Красивый стол.", "ru_adjective_agreement", "Красивый стол", "возможные падежи")
        self.assert_absent("красивая окно", "ru_adjective_agreement")
        self.assert_absent("интересную книги", "ru_adjective_agreement")

    def test_case_government_and_consistency(self):
        for text, surface, case in (
            ("В большой комнате тихо.", "В большой комнате", "предложный"),
            ("К старым друзьям.", "К старым друзьям", "дательный"),
            ("С интересной книгой.", "С интересной книгой", "творительный"),
            ("В большую комнату.", "В большую комнату", "винительный"),
            ("Без воды.", "Без воды", "родительный"),
            ("Между нами.", "Между нами", "творительный"),
        ):
            with self.subTest(text=text):
                self.assert_pattern(text, "ru_case_government", surface, case)
        p = self.assert_pattern("В большой комнате тихо.", "ru_adjective_agreement", "большой комнате", "предложный падеж")
        self.assertNotIn("дательный", p["meaning"])
        self.assert_absent("к книгу", "ru_case_government")
        self.assert_absent("в красивую доме", "ru_case_government")

    def test_subject_predicate_person_number_gender(self):
        for text, surface, match in (
            ("Дети читали книгу.", "Дети читали", "множественное число"),
            ("Мы читаем.", "Мы читаем", "1-е лицо"),
            ("Она читала.", "Она читала", "женский род"),
            ("Он читает.", "Он читает", "3-е лицо"),
            ("Я не читаю.", "Я не читаю", "1-е лицо"),
        ):
            with self.subTest(text=text):
                self.assert_pattern(text, "ru_subject_verb_agreement", surface, match)
        for text in ("Они читает.", "Она читал.", "Я читаешь.", "книгу читает.", "в сад идёт."):
            with self.subTest(text=text):
                self.assert_absent(text, "ru_subject_verb_agreement")

    def test_compound_future(self):
        self.assert_pattern("Я буду читать.", "ru_compound_future", "буду читать", "несовершенного вида")
        self.assert_pattern("Я не буду читать.", "ru_compound_future", "не буду читать", "отрицает")
        self.assert_pattern("Она будет завтра читать.", "ru_compound_future", "будет завтра читать")
        for text in ("Буду прочитать.", "Будет учителем.", "Он был читать.", "Буду. Читать."):
            with self.subTest(text=text):
                self.assert_absent(text, "ru_compound_future")

    def test_modals(self):
        for text, kind, surface in (
            ("Я могу читать.", "ru_modal_ability", "могу читать"),
            ("Она умеет плавать.", "ru_modal_ability", "умеет плавать"),
            ("Я хочу учиться.", "ru_modal_desire", "хочу учиться"),
            ("Нужно прочитать.", "ru_modal_necessity", "Нужно прочитать"),
            ("Он должен идти.", "ru_modal_necessity", "должен идти"),
            ("Он обязан ответить.", "ru_modal_necessity", "обязан ответить"),
            ("Можно войти.", "ru_modal_permission", "Можно войти"),
            ("Нельзя шуметь.", "ru_modal_prohibition", "Нельзя шуметь"),
            ("Я мог бы читать.", "ru_modal_ability", "мог бы читать"),
            ("Я не могу читать.", "ru_modal_ability", "не могу читать"),
        ):
            with self.subTest(text=text):
                self.assert_pattern(text, kind, surface)
        self.assert_absent("Он хочет книгу.", "ru_modal_desire")
        self.assert_absent("Можно, наверное, идти.", "ru_modal_permission")
        self.assert_absent("Должно быть, он дома.", "ru_modal_necessity")

    def test_reflexive_and_conditional(self):
        for text, surface in (("Он умывается.", "умывается"), ("Я учусь.", "учусь"), ("Можно учиться.", "учиться")):
            self.assert_pattern(text, "ru_reflexive", surface, "зависит от контекста")
        self.assert_absent("Я читаю.", "ru_reflexive")
        self.assert_pattern("Я бы не читал.", "ru_conditional", "бы не читал")
        self.assert_pattern("Он читал бы.", "ru_conditional", "читал бы")
        self.assert_pattern("Если бы я пришёл, мы остались бы.", "ru_conditional", "бы я пришёл")
        self.assert_pattern("Не читал бы.", "ru_conditional", "Не читал бы")
        for text in ("Он бы читает.", "Бы, читал.", "Он читал. Бы."):
            self.assert_absent(text, "ru_conditional")

    def test_exact_unicode_offsets_repeated_and_boundaries(self):
        text = "🐈 Я буду читать. Я буду читать.\nЯ буду\nчитать."
        result = [p for p in self.patterns(text) if p["id"] == "ru_compound_future"]
        self.assertEqual([p["start"] for p in result], [4, 19, 34])
        self.assertEqual([p["surface"] for p in result], ["буду читать", "буду читать", "буду\nчитать"])
        for text in ("буду, читать", "буду\n\nчитать", "буду 🐈 читать", "буду English читать"):
            self.assert_absent(text, "ru_compound_future")

    def test_no_display_string_inference_or_legacy_fake(self):
        tokens = ru.analyze("Я буду читать.")
        for t in tokens:
            for part in t.get("m", []):
                part["d"] = "unrelated label"
        self.assertTrue(any(p["id"] == "ru_compound_future" for p in recognize(tokens)))
        for t in tokens:
            for part in t.get("m", []):
                part.pop("features", None)
                part.pop("alternatives", None)
        self.assertEqual(recognize(tokens), [])
        self.assertEqual(recognize([]), [])
        # The recognizer does not run the morphology a second time.
        with patch.object(ru, "_morph", side_effect=AssertionError):
            self.assertEqual(recognize(tokens), [])
