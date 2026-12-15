import unittest
from unittest.mock import Mock, patch
from app.nlp.alignment.labse import LabseEmbeddingProvider


class LabseTests(unittest.TestCase):
    def setUp(self):
        self.provider = LabseEmbeddingProvider()
        self.model = Mock()
        self.model.max_seq_length = 8
        self.model.tokenizer.return_value = {"input_ids": [1, 2, 3]}
        self.model.encode.return_value.tolist.return_value = [[1., 0.], [0., 1.]]

    def test_lazy(self):
        self.assertIsNone(self.provider._model)
        with patch.object(self.provider, "_load") as load:
            self.assertEqual(self.provider.encode([]), [])
            load.assert_not_called()

    def test_batch(self):
        with patch.object(self.provider, "_load", return_value=self.model):
            self.assertEqual(self.provider.encode(["猫。", "Кот."]), [[1., 0.], [0., 1.]])
        self.model.encode.assert_called_once_with(["猫。", "Кот."], batch_size=8,
            normalize_embeddings=True, convert_to_numpy=True, show_progress_bar=False)
        self.model.tokenizer.assert_any_call("猫。", truncation=False, add_special_tokens=True)

    def test_overlong(self):
        self.model.tokenizer.return_value = {"input_ids": list(range(9))}
        with patch.object(self.provider, "_load", return_value=self.model):
            with self.assertRaises(ValueError):
                self.provider.encode(["long"])
        self.model.encode.assert_not_called()

    def test_invalid_batch(self):
        with self.assertRaises(ValueError):
            LabseEmbeddingProvider(batch_size=0)

    def test_cached_model(self):
        self.provider._model = self.model
        self.assertIs(self.provider._load(), self.model)
