"""Read-only lesson catalog: existing GrammarItem records plus rule documentation.

Stable keys are namespaced; pattern IDs are the recognizers' public IDs,
not translations of their display labels. No analyzer or MT call is required.
"""
from sqlalchemy import select
from sqlalchemy.orm import Session

from . import _grammar_view, english_articles
from .models import GrammarItem


def _pattern(id_, title, explanation, examples, *, aliases=(), pattern_ids=None):
    return dict(reference_id=f"pattern:{id_}", title=title, explanation=explanation,
                examples=[dict(src=src, ru=ru) for src, ru in examples],
                kind="pattern", level=None, aliases=list(aliases),
                pattern_ids=list(pattern_ids if pattern_ids is not None else (id_,)),
                source="rule_reference", review_status="auto")


# Original short teaching examples; no claim of official exam level or review.
JA = (
    _pattern("aspect", "〜ている / 〜でいる — действие или состояние",
             "て-форма глагола + いる выражает действие в процессе или состояние, возникшее в результате действия. Значение зависит от глагола: 読んでいる — читает, 結婚している — состоит в браке.",
             [("本を読んでいる。", "Читаю книгу."), ("窓が開いている。", "Окно открыто.")],
             aliases=("ている", "でいる")),
    _pattern("aspect_past", "〜ていた / 〜でいた — действие или состояние в прошлом",
             "て-форма + いた (прошедшее от いる). Выражает действие, которое продолжалось в прошлом, либо состояние в прошлом. Не обязательно соответствует одному русскому времени.",
             [("雨が降っていた。", "Шёл дождь."), ("公園で遊んでいた。", "Играл в парке.")],
             aliases=("ていた", "でいた")),
    _pattern("obligation", "〜なければならない — необходимость",
             "Отрицательная основа + なければならない: буквально, если не сделать, не годится. Выражает необходимость. 行く → 行かない → 行かなければならない.",
             [("明日学校に行かなければならない。", "Завтра нужно идти в школу.")],
             aliases=("なければならない",)),
    _pattern("permission", "〜てもいい / 〜でもいい — разрешение",
             "て-форма + もいい: действие допустимо. В вопросе может служить просьбой о разрешении.",
             [("ここで待ってもいいですか。", "Можно здесь подождать?"), ("読んでもいいよ。", "Можешь прочитать.")],
             aliases=("てもいい", "でもいい")),
    _pattern("prohibition", "〜てはいけない / 〜ではいけない — запрет",
             "て-форма + はいけない: совершать действие нельзя. Не следует смешивать с разрешением на てもいい.",
             [("ここで泳いではいけない。", "Здесь нельзя плавать.")], aliases=("てはいけない", "ではいけない")),
    _pattern("ability", "〜ことができる — возможность",
             "Словарная форма глагола + ことができる выражает способность или возможность выполнить действие.",
             [("日本語で話すことができる。", "Могу говорить по-японски.")], aliases=("ことができる",)),
    _pattern("change", "〜ようになる — изменение",
             "Форма глагола + ようになる описывает приобретение способности или новое привычное состояние. Часто перед よう стоит потенциальная форма или отрицание.",
             [("日本語が読めるようになる。", "Научусь читать по-японски.")], aliases=("ようになる",)),
    _pattern("completion", "〜てしまう / 〜でしまう — завершённость",
             "て-форма + しまう подчёркивает завершённость. В зависимости от ситуации может выражать сожаление или нежелательный результат, но не всегда.",
             [("本を読んでしまう。", "Дочитаю книгу."), ("電車で寝てしまう。", "Ненароком засыпаю в поезде.")],
             aliases=("てしまう", "でしまう")),
    _pattern("preparation", "〜ておく / 〜でおく — заранее",
             "て-форма + おく: действие выполняют заранее или сохраняют полученный результат к нужному моменту.",
             [("明日のために準備しておく。", "Подготовлюсь к завтрашнему дню заранее.")], aliases=("ておく", "でおく")),
    _pattern("consequence", "だから — следствие",
             "Соединяет причину, известную из предыдущего высказывания, с выводом или следствием: «поэтому». Здесь речь о союзе в начале фразы.",
             [("雨だ。だから家にいる。", "Идёт дождь. Поэтому остаюсь дома.")], aliases=("だから",)),
)

# One lesson per productive time/aspect combination; the passive variants
# deliberately share a lesson instead of inventing dozens of near-duplicates.
_EN_ROWS = (
    ("present_simple", "Present Simple", "V / V-s; в вопросах и отрицаниях do/does + V (кроме be и модальных). Регулярные действия, факты, состояния.", "She reads every day.", "Она читает каждый день."),
    ("present_continuous", "Present Continuous", "Am/is/are + V-ing. Действие в процессе, временная ситуация или запланированная договорённость.", "She is reading now.", "Она сейчас читает."),
    ("present_perfect", "Present Perfect", "Have/has + V3. Связь прошлого действия или состояния с настоящим; не обычное действие в завершённом прошлом с точной датой.", "She has read the letter.", "Она прочитала письмо."),
    ("present_perfect_continuous", "Present Perfect Continuous", "Have/has been + V-ing. Длительность действия до настоящего или недавнего момента с актуальным результатом.", "She has been reading for an hour.", "Она читает уже час."),
    ("past_simple", "Past Simple", "V2 (или did + V); для be — was/were. Действие или состояние в прошлом.", "She read the letter yesterday.", "Она прочитала письмо вчера."),
    ("past_continuous", "Past Continuous", "Was/were + V-ing. Действие в процессе в определённый момент прошлого.", "She was reading at noon.", "В полдень она читала."),
    ("past_perfect", "Past Perfect", "Had + V3. Действие или состояние, предшествующее другому моменту в прошлом.", "She had read the letter before dinner.", "Она прочитала письмо до ужина."),
    ("past_perfect_continuous", "Past Perfect Continuous", "Had been + V-ing. Длительность действия до некоторого момента в прошлом.", "She had been reading for an hour when I arrived.", "Когда я пришёл, она читала уже час."),
    ("future_simple", "Future Simple", "Will + V. Прогноз, обещание, решение или намерение; will не единственный способ выражения будущего.", "She will read the letter tomorrow.", "Она прочитает письмо завтра."),
    ("future_continuous", "Future Continuous", "Will be + V-ing. Действие в процессе в будущем.", "She will be reading at noon.", "В полдень она будет читать."),
    ("future_perfect", "Future Perfect", "Will have + V3. Действие, результат которого ожидается к будущему моменту.", "She will have read the letter by noon.", "К полудню она прочитает письмо."),
    ("future_perfect_continuous", "Future Perfect Continuous", "Will have been + V-ing. Длительность действия к моменту в будущем.", "By noon she will have been reading for an hour.", "К полудню она будет читать уже час."),
    ("modal_simple", "Modal + verb", "Модальный глагол + V без to (can, must, may, should и др.). Возможность, необходимость, разрешение и другие значения.", "You can read it.", "Ты можешь это прочитать."),
    ("modal_continuous", "Modal Continuous", "Модальный глагол + be + V-ing. Модальное значение относится к действию в процессе.", "She may be reading.", "Возможно, она читает."),
    ("modal_perfect", "Modal Perfect", "Модальный глагол + have + V3. Модальная оценка предшествующего действия.", "She might have read it.", "Возможно, она это прочитала."),
    ("modal_perfect_continuous", "Modal Perfect Continuous", "Модальный глагол + have been + V-ing. Модальная оценка продолжавшегося действия.", "She must have been reading.", "Должно быть, она читала."),
    ("be_going_to", "Be going to + verb", "Am/is/are или was/were + going to + V. Намерение или прогноз; буквальное движение к цели также возможно.", "She is going to read the book.", "Она собирается прочитать книгу."),
    ("used_to", "Used to + verb", "Used to + V: привычка или состояние в прошлом, обычно уже не актуальные. Не путать с be used to + существительное или V-ing.", "I used to read here.", "Раньше я читал здесь."),
)
EN = tuple(_pattern("en_" + key, title, explanation, [(src, ru)])
           for key, title, explanation, src, ru in _EN_ROWS) + (
    _pattern("en_passive", "Passive voice — страдательный залог",
             "Be в нужной форме + V3. Подлежащее обозначает участника, на которого направлено действие; исполнитель может быть назван после by. При совмещении с временем и аспектом: is written, was being written, has been written, will be written. Некоторые сочетания be + V3 могут описывать состояние, а не действие. Сложные формы Perfect Continuous Passive грамматически возможны, но редки.",
             [("The letter was written yesterday.", "Письмо было написано вчера."),
              ("The door is being repaired.", "Дверь ремонтируют."),
              ("The book has been translated.", "Книгу перевели.")],
             aliases=("пассив", "passive", "be + V3"),
             pattern_ids=tuple("en_" + key + "_passive" for key, *_ in _EN_ROWS
                               if key not in {"be_going_to", "used_to"})),
)

_RU_ROWS = (
    ("case_government", "Предлог + падежная форма", "Предлог требует определённого падежа. Некоторые предлоги допускают несколько падежей в зависимости от смысла: в комнату (направление, винительный) / в комнате (место, предложный).", "Я иду к другу. Я в комнате."),
    ("adjective_agreement", "Согласование прилагательного и существительного", "Полное прилагательное согласуется с существительным в числе, падеже, а в единственном числе — и в роде. Сравните: интересная книга, интересную книгу, интересные книги.", "Я читаю интересную книгу."),
    ("subject_verb_agreement", "Согласование подлежащего и сказуемого", "Личная форма глагола согласуется с подлежащим по числу, а в настоящем/будущем — по лицу. В прошедшем единственного числа различается род. Анализ соседних слов сам по себе не доказывает синтаксическую связь.", "Дети читали. Я читаю."),
    ("compound_future", "Составное будущее время", "Будущая личная форма «быть» + инфинитив несовершенного вида. Глаголы совершенного вида имеют простое будущее: прочитаю.", "Я буду читать книгу."),
    ("reflexive", "Возвратная форма глагола", "Постфикс -ся/-сь может выражать действие на себя, взаимность, страдательное значение и другие значения. Не всякий возвратный глагол обозначает действие на себя.", "Он умывается. Друзья встречаются."),
    ("conditional", "Сослагательное наклонение", "Форма прошедшего времени + частица бы/б выражает условие, пожелание или гипотетическую ситуацию. Частица не обязана стоять сразу после глагола.", "Если бы было тепло, я бы пошёл гулять."),
    ("modal_ability", "Возможность / способность", "Мочь + инфинитив выражает возможность; уметь + инфинитив чаще обозначает навык.", "Она умеет плавать. Я могу помочь."),
    ("modal_desire", "Желание", "Хотеть + инфинитив выражает желание совершить действие.", "Я хочу читать."),
    ("modal_necessity", "Необходимость / обязанность", "Нужно, надо, необходимо или должен + инфинитив выражает необходимость или обязанность. Должен согласуется в роде и числе.", "Нужно идти. Она должна прийти."),
    ("modal_permission", "Возможность / разрешение", "Можно + инфинитив выражает возможность или разрешение; конкретный смысл зависит от ситуации.", "Здесь можно читать."),
    ("modal_prohibition", "Запрет / невозможность", "Нельзя + инфинитив выражает запрет либо невозможность совершить действие.", "Здесь нельзя шуметь."),
)
RU = tuple(_pattern("ru_" + key, title, explanation, [(src, "")])
           for key, title, explanation, src in _RU_ROWS)
PATTERNS = {"ja": JA, "en": EN, "ru": RU, "ko": ()}


def catalog(db: Session, lang: str) -> list[dict]:
    # The existing database is authoritative for seeded and manually edited
    # entries, including contextual homographs and their reviewed content.
    rows = db.scalars(select(GrammarItem).where(
        GrammarItem.lang == lang, GrammarItem.status.in_(("auto", "reviewed"))
    ).order_by(GrammarItem.key)).all()
    result = [
        dict(**_grammar_view(row), aliases=list(dict.fromkeys([row.key, *(row.aliases or [])])),
             pattern_ids=[], source=row.source, review_status=row.status)
        for row in rows
    ]
    if lang == "en":
        for form in ("a", "the"):
            article = english_articles.article(form, form, "DET")
            if form == "a":
                article["title"] = "a / an — неопределённый артикль"
            result.append(dict(**article, aliases=["a", "an"] if form == "a" else ["the"],
                               pattern_ids=[], source="rule_reference", review_status="auto"))
    result.extend(PATTERNS[lang])
    return sorted(result, key=lambda row: (row["kind"], row["title"], row["reference_id"]))
