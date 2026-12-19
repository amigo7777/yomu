"""Real local spaCy model and deterministic English grammar candidates."""
import pytest
from app import nlp
from app.nlp.en import correct_legacy_token
from app.nlp.en_grammar import recognize


@pytest.mark.parametrize("text,surface,pattern", [
    ("They read books every day.", "read", "Present Simple"),
    ("She read a book yesterday.", "read", "Past Simple"),
    ("She will read a book.", "will read", "Future Simple"),
    ("I am reading a book.", "am reading", "Present Continuous"),
    ("The children were reading a book.", "were reading", "Past Continuous"),
    ("I will be reading.", "will be reading", "Future Continuous"),
    ("They have read.", "have read", "Present Perfect"),
    ("She had read the book.", "had read", "Past Perfect"),
    ("He will have read it.", "will have read", "Future Perfect"),
    ("I have been waiting.", "have been waiting", "Present Perfect Continuous"),
    ("I had been reading.", "had been reading", "Past Perfect Continuous"),
    ("He will have been reading.", "will have been reading", "Future Perfect Continuous"),
    ("They are read aloud.", "are read", "Present Simple Passive"),
    ("The door was being opened.", "was being opened", "Past Continuous Passive"),
    ("He has been invited.", "has been invited", "Present Perfect Passive"),
    ("The door had been opened.", "had been opened", "Past Perfect Passive"),
    ("They will be invited.", "will be invited", "Future Simple Passive"),
    ("He can read.", "can read", "Modal + verb"),
    ("He might have gone.", "might have gone", "Modal Perfect"),
    ("He must be reading.", "must be reading", "Modal Continuous"),
    ("He would have been reading.", "would have been reading", "Modal Perfect Continuous"),
    ("Mary may be invited.", "may be invited", "Modal Passive"),
    ("He couldn't read.", "couldn't read", "Modal + verb"),
    ("He couldn’t read.", "couldn’t read", "Modal + verb"),
    ("She hasn't been reading.", "hasn't been reading", "Present Perfect Continuous"),
    ("She's been reading.", "'s been reading", "Present Perfect Continuous"),
    ("She’s been reading.", "’s been reading", "Present Perfect Continuous"),
    ("She’d been reading.", "’d been reading", "Past Perfect Continuous"),
    ("I’m reading a book.", "’m reading", "Present Continuous"),
    ("I'll be reading.", "'ll be reading", "Future Continuous"),
    ("He won't have read it.", "won't have read", "Future Perfect"),
    ("I've read the book.", "'ve read", "Present Perfect"),
    ("Were they reading?", "Were they reading", "Past Continuous"),
    ("Have the children been reading?", "Have the children been reading", "Present Perfect Continuous"),
    ("Will she have been reading?", "Will she have been reading", "Future Perfect Continuous"),
    ("He was not reading.", "was not reading", "Past Continuous"),
    ("He did not read.", "did not read", "Past Simple"),
    ("She will probably read.", "will probably read", "Future Simple"),
    ("I am not ready.", "am not", "Present Simple"),
    ("They are going to read.", "are going to read", "Be going to + verb"),
    ("They were going to leave.", "were going to leave", "Be going to + verb"),
    ("I used to read.", "used to read", "Used to + verb"),
])
def test_constructions(text, surface, pattern):
    tokens = nlp.analyze("en", text)
    assert "".join(t["s"] for t in tokens) == text
    candidates = recognize(tokens)
    assert [(g["surface"], g["pattern"]) for g in candidates] == [(surface, pattern)]
    assert candidates[0]["status"] == "candidate"
    for g in candidates:
        assert text[g["start"]:g["end"]] == g["surface"]


@pytest.mark.parametrize("text,expected", [
    ("I have a book.", [("have", "Present Simple")]),
    ("He is happy.", [("is", "Present Simple")]),
    ("I wanted to read.", [("wanted", "Past Simple")]),
    ("Reading books is fun.", [("is", "Present Simple")]),
    ("I had the door repaired.", [("had", "Past Simple")]),
    ("They are going to school.", [("are going", "Present Continuous")]),
    ("I used a pen to write.", [("used", "Past Simple")]),
    ("A broken window.", []),
    ("He has, in fact, read the book.", []),
    ("She's gone home.", []),  # ambiguous clitic: do not claim passive
    ("She's gone.", []),
    ("", []),
    ("  \r\n ", []),
])
def test_abstention_and_homographs(text, expected):
    assert [(g["surface"], g["pattern"]) for g in recognize(nlp.analyze("en", text))] == expected


def test_repeated_unicode_ranges():
    text = "🐈 I was reading. I was reading."
    items = recognize(nlp.analyze("en", text))
    assert [(g["start"], g["end"]) for g in items] == [(4, 15), (19, 30)]
    assert all(text[g["start"]:g["end"]] == "was reading" for g in items)


def test_punctuation_and_blank_lines_block_linked_auxiliaries():
    # Build intentionally linked POS/dependencies across a boundary, so
    # the test checks the recognizer rather than relying on parser guesses.
    for separator in [", ", ". ", "\r\n\r\n", "🐈 "]:
        tokens = [
            {"s": "was", "t": "w", "m": [{"f": "was", "l": "be", "p": "AUX", "tag": "VBD", "dep": "aux", "head": 3 + len(separator)}]},
            {"s": separator, "t": "x"},
            {"s": "reading", "t": "w", "m": [{"f": "reading", "l": "read", "p": "VERB", "tag": "VBG", "dep": "ROOT", "head": 3 + len(separator)}]},
        ]
        assert recognize(tokens) == []


def test_legacy_tokens_do_not_invent_syntax():
    tokens = [{"s": "was", "t": "w", "m": [{"f": "was", "l": "be", "p": "AUX", "d": "вспомогательный глагол, прошедшее время"}]},
              {"s": " ", "t": "x"},
              {"s": "reading", "t": "w", "m": [{"f": "reading", "l": "read", "p": "VERB", "d": "глагол, настоящее время, причастие, продолженная форма"}]}]
    assert recognize(tokens) == []
    fixed = correct_legacy_token(tokens[-1])
    assert fixed["m"][0]["d"] == "глагол, форма на -ing"
    assert correct_legacy_token(fixed) == fixed
    assert recognize([tokens[0], tokens[1], fixed]) == []


def test_nonfinite_labels_are_not_clause_tense():
    def parts(text):
        return {p["f"]: p for token in nlp.analyze("en", text) for p in token.get("m", [])}
    reading = parts("The children were reading a book.")
    assert reading["reading"]["d"] == "глагол, форма на -ing"
    assert "прошедшее время" in reading["were"]["d"]
    read = parts("They have read the book.")
    assert "III форма" in read["read"]["d"]
    assert "прошедшее время" not in read["read"]["d"]
    assert "настоящее время" not in read["read"]["d"]
    assert "перфектная форма" not in read["read"]["d"]

def test_short_contraction_never_mislabeled_as_present_simple():
    candidates = recognize(nlp.analyze("en", "She's reading."))
    assert [g["pattern"] for g in candidates] in ([], ["Present Continuous"])
