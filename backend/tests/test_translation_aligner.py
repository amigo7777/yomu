import unittest
from app.nlp.russian import segment_russian_sentences
from app.nlp.alignment import TranslationAligner, AlignmentProfile
from app.nlp.alignment.dynamic import DynamicProgrammingAligner
from app.providers.result import SourceSpan, assemble


class FakeEncoder:
    def __init__(self, mapping):
        self.mapping = mapping

    def encode(self, texts):
        return [self.mapping.get(t, (0, 0, 1)) for t in texts]


class AlignmentTests(unittest.TestCase):
    def test_russian_offsets(self):
        text = "  А. С. Пушкин жил в г. Москве. Число 3.14. «Да!»"
        segments = segment_russian_sentences(text)
        self.assertEqual([s.text for s in segments],
                         ["А. С. Пушкин жил в г. Москве.", "Число 3.14.", "«Да!»"])
        self.assertTrue(all(text[s.start:s.end] == s.text for s in segments))

    def test_dynamic_transitions(self):
        for a,b in [(1,1),(1,2),(2,1),(2,2),(1,0),(0,1)]:
            with self.subTest(a=a,b=b):
                path = DynamicProgrammingAligner().align(a,b,
                    lambda i,j,x,y: 0 if (x,y)==(a,b) else 1)
                self.assertEqual([(s.a,s.b) for s in path], [(a,b)])

    def test_empty(self):
        self.assertEqual(DynamicProgrammingAligner().align(0,0,lambda *a: 0), ())

    def test_invalid_cost(self):
        with self.assertRaises(ValueError):
            DynamicProgrammingAligner().align(1,1,lambda *a: float("nan"))

    def test_global_optimum(self):
        path = DynamicProgrammingAligner().align(2,2,
            lambda i,j,a,b: 0.4 if (a,b)==(2,2) else 0.3 if (a,b)==(1,1) else 2)
        self.assertEqual([(s.a,s.b) for s in path], [(2,2)])

    def test_semantic_alignment(self):
        src = "猫。犬。"
        result = assemble(src,"ja","ru","test","test",[(SourceSpan(src,0,len(src)),"Кот. Пёс.")])
        encoder = FakeEncoder({"猫。":(1,0,0),"Кот.":(1,0,0),"犬。":(0,1,0),"Пёс.":(0,1,0)})
        aligned = TranslationAligner(encoder, profile=AlignmentProfile(length_ratio=2)).align(result)
        self.assertEqual([u.alignment_type for u in aligned.units], ["1:1","1:1"])
        for u in aligned.units:
            self.assertEqual(result.source_text[u.source_start:u.source_end], aligned.source_segments[u.source_indices[0]].text)
            self.assertEqual(result.translation[u.target_start:u.target_end], aligned.target_segments[u.target_indices[0]].text)

    def test_merge(self):
        src = "猫。犬。"
        result = assemble(src,"ja","ru","test","test",[(SourceSpan(src,0,len(src)),"Кот и пёс.")])
        encoder = FakeEncoder({"猫。 犬。":(1,0,0),"Кот и пёс.":(1,0,0),"猫。":(-1,0,0),"犬。":(-1,0,0)})
        aligned = TranslationAligner(encoder, profile=AlignmentProfile(length_ratio=2)).align(result)
        self.assertEqual([u.alignment_type for u in aligned.units], ["2:1"])

    def test_group_boundaries(self):
        result = assemble("猫。猫。","ja","ru","test","test",[(SourceSpan("猫。",0,2),"Кот."),(SourceSpan("猫。",2,4),"Кот.")])
        aligned = TranslationAligner(FakeEncoder({})).align(result)
        self.assertEqual([u.source_indices for u in aligned.units], [(0,),(1,)])
        self.assertEqual([u.group_index for u in aligned.units], [0,1])

    def test_omission(self):
        result = assemble("猫。","ja","ru","test","test",[(SourceSpan("猫。",0,2),"")])
        aligned = TranslationAligner(FakeEncoder({})).align(result)
        self.assertEqual(aligned.units[0].status,"possible_omission")
        self.assertIsNone(aligned.units[0].target_start)

    def test_unsupported_language(self):
        result = assemble("","fr","ru","test","test",[])
        with self.assertRaises(ValueError):
            TranslationAligner(FakeEncoder({})).align(result)

    def test_invalid_embedding(self):
        result = assemble("猫。","ja","ru","test","test",[(SourceSpan("猫。",0,2),"Кот.")])
        with self.assertRaises(ValueError):
            TranslationAligner(FakeEncoder({"猫。":(0,0,0)})).align(result)
