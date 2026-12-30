"""Catalog data, identity, existing recognizer contracts, and authenticated API."""
import json
from pathlib import Path
import unittest
from unittest.mock import Mock, patch

from fastapi.testclient import TestClient

from app.config import settings
from app.db import get_db
from app.kb import _grammar_view, english_articles
from app.kb.grammar_reference import catalog, PATTERNS
from app.kb.models import GrammarItem
from app.kb.seed import DATA
from app.main import app
from app.nlp.grammar_patterns import _RULES, ASPECT_IDS
from app.nlp.en_grammar import _classify, Morph
from app.nlp import ru_grammar
from app.security import create_token


def seed_rows(lang):
    path = DATA / f"grammar_{lang}.json"
    if not path.exists():
        return []
    return [GrammarItem(lang=lang, source="seed", status="auto", **row)
            for row in json.loads(path.read_text(encoding="utf-8"))]


class CatalogSession:
    def __init__(self):
        self.rows = seed_rows("ja") + seed_rows("ko")
        self.get = Mock(return_value=Mock())
        self.queries = []

    def scalars(self, statement):
        params = statement.compile().params
        self.queries.append(params)
        selected = [r for r in self.rows if r.lang == params["lang_1"]
                    and r.status in params["status_1"]]
        return Mock(all=lambda: selected)


class GrammarReferenceTests(unittest.TestCase):
    def setUp(self):
        self.db = CatalogSession()

    def test_seed_and_reviewed_records_are_authoritative(self):
        row = next(r for r in self.db.rows if r.lang == "ja" and r.key == "な@助動詞")
        row.explanation = "Проверенная редакция"
        row.status = "reviewed"
        items = catalog(self.db, "ja")
        by_id = {r["reference_id"]: r for r in items}
        self.assertEqual(len(items), 64 + len(PATTERNS["ja"]))
        self.assertEqual(by_id["item:な@助動詞"]["explanation"], row.explanation)
        self.assertEqual(by_id["item:な@助動詞"]["review_status"], "reviewed")
        self.assertEqual(_grammar_view(row)["reference_id"], "item:な@助動詞")
        self.assertNotEqual(by_id["item:な"]["title"], by_id["item:な@助動詞"]["title"])
        self.assertEqual(len(self.db.queries), 1)
        self.assertEqual(len(catalog(self.db, "ko")), 41)

    def test_korean_homographs_and_aliases_do_not_merge(self):
        items = {r["reference_id"]: r for r in catalog(self.db, "ko")}
        self.assertIn("는", items["item:은"]["aliases"])
        self.assertIn("item:는@ETM", items)
        self.assertIn("item:하@XSV", items)
        self.assertIn("item:하@XSA", items)

    def test_en_articles_share_same_content_and_identity(self):
        items = {r["reference_id"]: r for r in catalog(self.db, "en")}
        for form in ("a", "an", "the"):
            card = english_articles.article(form, form, "DET")
            article = items[card["reference_id"]]
            self.assertIn(form, article["aliases"])
            self.assertEqual(card["explanation"], article["explanation"])
            self.assertEqual(card["examples"], article["examples"])

    def test_unique_and_complete_pattern_ids(self):
        for lang in PATTERNS:
            with self.subTest(lang=lang):
                items = catalog(self.db, lang)
                ids = [r["reference_id"] for r in items]
                patterns = [p for r in items for p in r["pattern_ids"]]
                self.assertEqual(len(set(ids)), len(ids))
                self.assertEqual(len(set(patterns)), len(patterns))
                for row in items:
                    self.assertTrue(row["title"] and row["explanation"] and row["examples"])
                    self.assertTrue(all(ex["src"] for ex in row["examples"]))
                if lang == "ja":
                    self.assertEqual(set(patterns), {r[0] for r in _RULES})
                if lang == "ru":
                    expected = {"ru_case_government", "ru_adjective_agreement", "ru_subject_verb_agreement",
                                "ru_compound_future", "ru_reflexive", "ru_conditional"}
                    expected.update(v[0] for v in ru_grammar._MODAL_VERBS.values())
                    expected.update(v[0] for v in (ru_grammar._NECESSITY, ru_grammar._PERMISSION, ru_grammar._PROHIBITION))
                    self.assertEqual(set(patterns), expected)
                if lang == "ko":
                    self.assertFalse(patterns)

    def test_all_japanese_surfaces_are_searchable_in_their_exact_lesson(self):
        entries = catalog(self.db, "ja")
        by_pattern = {pid: entry for entry in entries for pid in entry["pattern_ids"]}
        for kind, surface, _ in _RULES:
            with self.subTest(kind=kind, surface=surface):
                self.assertIn(surface, by_pattern[kind]["aliases"])
        aspect = by_pattern["aspect"]
        self.assertEqual(aspect["reference_id"], "pattern:aspect")
        for kind in ASPECT_IDS:
            self.assertIs(by_pattern[kind], aspect)
        self.assertEqual(len(aspect["forms"]), 4)
        self.assertIn("ています", aspect["forms"][0]["polite"])
        self.assertIn("ていませんでした", aspect["forms"][-1]["polite"])
        self.assertFalse(any(e["reference_id"] == "pattern:aspect_past" for e in entries))

    def test_en_pattern_ids_follow_classifier(self):
        patterns = {p for r in PATTERNS["en"] for p in r["pattern_ids"]}
        # Every legal time/aspect/voice chain classified by the existing
        # recognizer must link to exactly one lesson (passives share one).
        for first_tag, first_lemma in (("VBP", None), ("VBD", None), ("MD", "will"), ("MD", "can")):
            for perfect in (False, True):
                for progressive in (False, True):
                    for passive in (False, True):
                        lemmas = (["have"] if perfect else []) + (["be"] if progressive else []) + (["be"] if passive else []) + ["read"]
                        tags = [first_tag] + (["VBN"] if perfect else []) + (["VBG"] if progressive else []) + (["VBN"] if passive else [])
                        if first_lemma:
                            lemmas.insert(0, first_lemma)
                            tags.insert(1, "VB")
                        chain = []
                        for i, (lemma, tag) in enumerate(zip(lemmas, tags)):
                            dep = "ROOT" if i == len(lemmas)-1 else ("auxpass" if passive and i == len(lemmas)-2 else "aux")
                            chain.append(Morph(lemma, lemma, "VERB" if dep == "ROOT" else "AUX", tag, dep, 0, i, i+1, 0))
                        result = _classify(chain)
                        self.assertIsNotNone(result, (lemmas, tags))
                        self.assertIn(result[0], patterns)
        self.assertTrue({"en_be_going_to", "en_used_to"}.issubset(patterns))

    def test_auth_validation_and_no_model_calls(self):
        app.dependency_overrides[get_db] = lambda: self.db
        self.addCleanup(app.dependency_overrides.pop, get_db)
        client = TestClient(app)
        self.addCleanup(client.close)
        with patch.object(settings, "jwt_secret", "test-grammar-secret" * 4):
            headers = {"Authorization": f"Bearer {create_token(1)}"}
            self.assertEqual(client.get("/api/grammar?lang=ja").status_code, 401)
            self.assertEqual(client.get("/api/grammar?lang=ja", headers={"Authorization":"Bearer invalid"}).status_code, 401)
            self.assertEqual(client.get("/api/grammar?lang=de", headers=headers).status_code, 422)
            self.assertEqual(client.get("/api/grammar", headers=headers).status_code, 422)
            with patch("app.providers.get_translator", side_effect=AssertionError("not a translation endpoint")):
                for lang in ("ja", "ko", "en", "ru"):
                    response = client.get("/api/grammar", params={"lang":lang}, headers=headers)
                    self.assertEqual(response.status_code, 200, response.text)
                    self.assertEqual(response.json()["lang"], lang)
                    self.assertEqual(response.json()["explanation_lang"], "ru")
                    self.assertTrue(response.json()["entries"])
                    if lang == "ja":
                        aspect = next(e for e in response.json()["entries"] if e["reference_id"] == "pattern:aspect")
                        self.assertEqual(len(aspect["forms"]), 4)
                        self.assertEqual(set(aspect["pattern_ids"]), set(ASPECT_IDS))
            self.assertIn("/api/grammar", app.openapi()["paths"])
