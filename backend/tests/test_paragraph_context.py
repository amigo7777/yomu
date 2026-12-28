import unittest

from app.nlp.paragraph_context import ParagraphPartitionProfile, partition_two


class Encoder:
    def __init__(self, mapping):
        self.mapping = mapping
        self.calls = []

    def encode(self, texts):
        self.calls.append(list(texts))
        return [self.mapping[t] for t in texts]


class ParagraphPartitionTests(unittest.TestCase):
    def test_exact_unicode_offsets_three_target_sentences(self):
        target = "  😀Кошка спит. Она дома.  Собака бежит. "
        source = ("猫が眠る。家にいる。", "犬が走る。")
        encoder = Encoder({source[0]: [1, 0], source[1]: [0, 1],
                           "😀Кошка спит.": [1, 0], "Она дома.  Собака бежит.": [.8, .2],
                           "😀Кошка спит. Она дома.": [1, 0], "Собака бежит.": [0, 1]})
        result = partition_two(source, target, "ru", encoder)
        self.assertEqual(result.status, "accepted")
        self.assertEqual(result.candidate_count, 2)
        self.assertEqual(len(encoder.calls), 1)
        self.assertEqual([p.text for p in result.parts], ["😀Кошка спит. Она дома.", "Собака бежит."])
        for part in result.parts:
            self.assertEqual(target[part.start:part.end], part.text)

    def test_single_candidate_not_unconditional(self):
        src = ("猫。", "犬。")
        target = "The cat sleeps. The dog runs."
        good = Encoder({src[0]: [1, 0], src[1]: [0, 1],
                        "The cat sleeps.": [1, 0], "The dog runs.": [0, 1]})
        result = partition_two(src, target, "en", good)
        self.assertEqual(result.status, "accepted")
        self.assertIsNone(result.margin)
        bad = Encoder({src[0]: [0, 1], src[1]: [1, 0],
                       "The cat sleeps.": [1, 0], "The dog runs.": [0, 1]})
        self.assertEqual(partition_two(src, target, "en", bad).reason, "low_similarity")

    def test_ambiguous_boundary_and_assignment(self):
        src = ("猫。", "犬。")
        target = "Cat. Also. Dog."
        mapping = {src[0]: [1, 0], src[1]: [0, 1], "Cat.": [1, 0], "Cat. Also.": [1, 0],
                   "Also. Dog.": [0, 1], "Dog.": [0, 1]}
        self.assertEqual(partition_two(src, target, "en", Encoder(mapping)).reason, "ambiguous_boundary")
        mapping = {k: [1, 0] for k in mapping}
        self.assertEqual(partition_two(src, target, "en", Encoder(mapping)).reason, "ambiguous_assignment")

    def test_no_boundary_or_limits_without_encoder(self):
        enc = Encoder({})
        self.assertEqual(partition_two(("猫。", "犬。"), "Cat and dog.", "en", enc).reason,
                         "no_target_boundary")
        self.assertEqual(partition_two(("猫。", "犬。"), "Cat. Also. Dog.", "en", enc,
                                      ParagraphPartitionProfile(max_target_sentences=2)).reason,
                         "sentence_budget")
        self.assertEqual(enc.calls, [])

    def test_invalid_embedding(self):
        enc = Encoder({"猫。": [0, 0], "犬。": [0, 1], "Cat.": [1, 0], "Dog.": [0, 1]})
        with self.assertRaises(ValueError):
            partition_two(("猫。", "犬。"), "Cat. Dog.", "en", enc)
