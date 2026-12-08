import json
import unittest

from app.enrich import core


def items():
    return [
        {"id": "1", "key": "食べる", "level": "N5", "entries": [{"reading": "たべる", "en": ["to eat"]}]},
        {"id": "2", "key": "猫", "level": "N5", "entries": [{"reading": "ねこ", "en": ["cat"]}]},
        {"id": "3", "key": "山", "level": None, "entries": [{"reading": "やま", "en": ["mountain"]}]},
    ]


def reply(*rows):
    return json.dumps([dict(id=i, ru=ru, confidence="high", note="") for i, ru in rows], ensure_ascii=False)


class ParseTests(unittest.TestCase):
    def test_ok_and_fenced_and_think(self):
        text = "<think>рассуждаю</think>\n```json\n" + reply(("1", ["есть", "кушать"]), ("2", ["кошка"])) + "\n```"
        ok, failed = core.parse_response(text, ["1", "2"])
        self.assertEqual(ok["1"]["ru"], ["есть", "кушать"])
        self.assertEqual(failed, {})

    def test_missing_nonlatin_and_long(self):
        text = reply(("1", ["eat"]), ("2", ["к" * 80]))
        ok, failed = core.parse_response(text, ["1", "2", "3"])
        self.assertEqual(ok, {})
        self.assertIn("кириллицы", failed["1"])
        self.assertIn("длинное", failed["2"])
        self.assertEqual(failed["3"], "нет в ответе")

    def test_empty_ru_is_allowed_and_dedup_and_limit(self):
        text = json.dumps([
            {"id": "1", "ru": [], "confidence": "high", "note": "частица"},
            {"id": "2", "ru": ["А", "а", "б", "в", "г", "д"], "confidence": "weird", "note": None},
        ], ensure_ascii=False)
        ok, failed = core.parse_response(text, ["1", "2"])
        self.assertEqual(ok["1"]["ru"], [])
        self.assertEqual(ok["2"]["ru"], ["А", "б", "в", "г"])
        self.assertEqual(ok["2"]["confidence"], "medium")
        self.assertEqual(ok["2"]["note"], "")

    def test_mixed_script_rejected_and_joined_values_split(self):
        text = json.dumps([
            {"id": "1", "ru": ["бizarre убийство"], "confidence": "high", "note": ""},
            {"id": "2", "ru": ["отпор; сарказм | перехват"], "confidence": "high", "note": "这里是中文"},
        ], ensure_ascii=False)
        ok, failed = core.parse_response(text, ["1", "2"])
        self.assertIn("латиница", failed["1"])
        self.assertEqual(ok["2"]["ru"], ["отпор", "сарказм", "перехват"])
        self.assertEqual(ok["2"]["note"], "")

    def test_garbage(self):
        ok, failed = core.parse_response("извините, не могу", ["1"])
        self.assertEqual(ok, {})
        self.assertIn("нет JSON", failed["1"])
        ok, failed = core.parse_response("[{broken]", ["1"])
        self.assertIn("некорректный", failed["1"])

    def test_foreign_and_duplicate_ids_ignored(self):
        text = reply(("9", ["чужое"]), ("1", ["есть"]), ("1", ["другое"]))
        ok, failed = core.parse_response(text, ["1"])
        self.assertEqual(ok["1"]["ru"], ["есть"])
        self.assertEqual(failed, {})


class BatchTests(unittest.TestCase):
    def test_retry_single_fixes_failed_item(self):
        calls = []

        def complete(system, user, max_tokens):
            calls.append(user)
            if len(calls) == 1:  # пачка: второе слово без кириллицы, третьего нет
                return reply(("1", ["есть"]), ("2", ["cat"]))
            if '"id":"2"' in user:
                return reply(("2", ["кошка"]))
            return "мусор"

        ok, failed = core.enrich_batch(complete, "word", "ja", items())
        self.assertEqual(sorted(ok), ["1", "2"])
        self.assertEqual(list(failed), ["3"])
        self.assertEqual(len(calls), 3)  # пачка + повтор для 2 и 3

    def test_single_item_not_retried(self):
        calls = []

        def complete(system, user, max_tokens):
            calls.append(1)
            return "мусор"

        ok, failed = core.enrich_batch(complete, "word", "ja", items()[:1])
        self.assertEqual(len(calls), 1)
        self.assertIn("1", failed)


class PromptAndEstimateTests(unittest.TestCase):
    def test_prompt_contains_data_and_rules(self):
        system, user = core.build_prompt("word", "ja", items())
        self.assertIn("японский", system)
        self.assertIn("JLPT", system)
        self.assertIn('"word":"食べる"', user)
        self.assertIn('"level":"N5"', user)
        self.assertNotIn('"level":null', user)

    def test_kanji_prompt(self):
        it = {"id": "山", "key": "山", "en": ["mountain"], "on": ["サン"], "kun": ["やま"], "strokes": 3}
        system, user = core.build_prompt("kanji", "ja", [it])
        self.assertIn("иероглиф", system)
        self.assertIn('"kanji":"山"', user)

    def test_estimate(self):
        est = core.estimate("word", "ja", items(), 2)
        self.assertEqual(est["batches"], 2)
        self.assertEqual(est["items"], 3)
        self.assertGreater(est["input_tokens"], 0)


class ReviewTests(unittest.TestCase):
    def test_verdicts(self):
        self.assertEqual(core.parse_verdict("ok", ""), ("ok", None))
        self.assertEqual(core.parse_verdict(" Да ", ""), ("ok", None))
        self.assertEqual(core.parse_verdict("-", ""), ("bad", None))
        self.assertEqual(core.parse_verdict("", ""), (None, None))
        self.assertEqual(core.parse_verdict("хм", "")[0], "unknown")
        self.assertEqual(core.parse_verdict("bad", "кошка | кот"), ("fix", ["кошка", "кот"]))
        self.assertEqual(core.parse_verdict("", "а; б"), ("fix", ["а", "б"]))


if __name__ == "__main__":
    unittest.main()
