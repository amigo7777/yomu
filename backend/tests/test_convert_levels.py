import csv
import json
import os
import tempfile
import unittest

from scripts import convert_levels as c


class ConvertTests(unittest.TestCase):
    def test_json_csv_and_filename_level(self):
        with tempfile.TemporaryDirectory() as d:
            j = os.path.join(d, "all.json")
            json.dump({"挨拶": [{"reading": "あいさつ", "level": 3}], "猫": [{"reading": "ねこ", "level": 5}]},
                      open(j, "w", encoding="utf-8"), ensure_ascii=False)
            t = os.path.join(d, "n5.csv")
            open(t, "w", encoding="utf-8-sig").write("Kanji,Hiragana,English\n猫,ねこ,cat\n,あげる (=やる),give\n")
            h = os.path.join(d, "lv.csv")
            open(h, "w", encoding="utf-8").write("word,jlpt,reading\n挨拶,N5,あいさつ\n")
            best = c.convert(src for p in (j, t, h) for src in (c.read_json(p) if p.endswith(".json") else c.read_csv(p)))
        self.assertEqual(best["挨拶"][0], "N5")  # из двух уровней берётся более лёгкий
        self.assertEqual(best["猫"], ("N5", "ねこ"))
        self.assertEqual(best["あげる"][0], "N5")  # пометка в скобках отрезается, уровень из имени файла


if __name__ == "__main__":
    unittest.main()
