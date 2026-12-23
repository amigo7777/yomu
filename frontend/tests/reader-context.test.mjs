import test from "node:test";
import assert from "node:assert/strict";
import { readFile } from "node:fs/promises";
import ts from "typescript";

// The helper has type-only imports. Use the existing TypeScript compiler and
// native Node test runner; no extra test dependency or generated build directory.
const source = await readFile(new URL("../src/readerContext.ts", import.meta.url), "utf8");
const { outputText } = ts.transpileModule(source, {
  compilerOptions: { target: ts.ScriptTarget.ES2020, module: ts.ModuleKind.ESNext },
});
const {
  cpLength, cpSlice, validRange, tokenRanges, wordSelection, phraseSelection, rangeRequest,
  sentenceRequest, relativeSelection, makeContextInput, reuseTranslation,
  responseMatchesInput, suggestedMatch, splitHighlight, translationMatchesLanguage, ContextCache, displayGloss,
  expressionInput, validatedExpressions, expressionsForResponse, lookupMatchesLanguage, canSaveLookup, makeVocabSave, vocabKey, vocabSavedWords,
} = await import("data:text/javascript;base64," + Buffer.from(outputText).toString("base64"));

test("expression range reuses exact sentence and selected occurrence", () => {
  const q = para([x("🐈 "), w("He"), x(" "), w("gave"), x(" "), w("up"), x(". "), w("She"), x(" "), w("gave"), x(" "), w("up"), x(".")]);
  // Old books may not have server sentence ranges; bounded exact paragraph fallback.
  const selection = wordSelection(q, 4, 9);
  const input = expressionInput(q, selection, "en", "ja");
  assert.equal(input.source_start, 18);
  assert.equal(input.source_end, 22);
  assert.equal(input.text, q.text);
  assert.equal(input.target_lang, "ja");
  assert.equal(expressionInput({...q, text:"changed"}, selection, "en", "ja"), null);
});

test("expression candidates reject stale offsets, target language and unrelated occurrences", () => {
  const text = "🐈 He gave up. She gave up.";
  const input = {lang:"en", target_lang:"ru", text, source_start:18, source_end:22, offset_encoding:"unicode_codepoint"};
  const row = {id:"en-give-up", source_lang:"en", canonical:"give up", surface:"gave up", start:18, end:25,
    kind:"phrasal_verb", gloss_lang:"ru", gloss:"сдаться", status:"candidate", source:"yomu_expression_lexicon", version:"1"};
  const output = {source_lang:"en", target_lang:"ru", source_start:18, source_end:22,
    offset_encoding:"unicode_codepoint", expressions:[row]};
  assert.deepEqual(expressionsForResponse(input, output), [row]);
  assert.deepEqual(expressionsForResponse(input, {...output, target_lang:"ja"}), []);
  assert.deepEqual(expressionsForResponse(input, {...output, source_start:5}), []);
  for (const bad of [{...row, start:5, end:12}, {...row, end:26}, {...row, status:"suggested"},
                     {...row, gloss_lang:"ja"}, {...row, surface:"give up"}, {...row, gloss:""}]) {
    assert.deepEqual(expressionsForResponse(input, {...output, expressions:[bad]}), []);
  }
  assert.deepEqual(validatedExpressions(text,"en","ru",undefined), []);
  assert.deepEqual(validatedExpressions(text,"en","ru",[row,row]), []);
});

const w = (s, m) => ({ s, t: "w", l: s, ...(m ? { m: m.map(f => ({ f })) } : {}) });
const x = s => ({ s, t: "x" });
const para = tokens => ({ idx: 4, text: tokens.map(t => t.s).join(""), tokens });
const p = para([x("🐈"), w("手"), w("を"), w("上げた"), x("。 "), w("問題"), w("を"), w("解決する"),
                w("手"), w("が"), w("ある"), x("。")]);
const translation = (text, target_lang = "ru", source_lang = "ja") => ({ translation: text, source_lang, target_lang });
const alignment = (target_lang = "ru", source_lang = "ja") => ({ source_lang, target_lang, offset_encoding: "unicode_codepoint" });
const direct = { lang: "ja", text: "手を上げた。", source_start: 0, source_end: 1,
  source_kind: "word", offset_encoding: "unicode_codepoint", translation: "🐈 Он поднял руку.",
  target_lang: "ru", alignment: null, mode: "alignment" };
function resultFor(input = direct) {
  const target = input.translation, word = input.target_lang === "en" ? "hand" : "руку";
  const start = cpLength(target.slice(0, target.indexOf(word)));
  return {
    offset_encoding: "unicode_codepoint", source_kind: input.source_kind, mode: "alignment",
    status: "suggested", reason: "span_threshold_and_margin_met",
    context: { source_lang: input.lang, source_text: input.text, source_start: 0, source_end: cpLength(input.text),
      occurrence: { start: input.source_start, end: input.source_end, token: { s: cpSlice(input.text, input.source_start, input.source_end) } },
      target_status: "available", target: { lang: input.target_lang, text: target, start: 0, end: cpLength(target), scope: "single_sentence" } },
    lexical: { assessments: [{ candidate: { gloss: "hand; arm", gloss_lang: "en", reading_match: "match" } }] },
    word_alignment: { status: "suggested", suggested_span: { start, end: start+cpLength(word), text: word }, suggested_candidate_index: 0 },
  };
}

test("Unicode ranges distinguish repeated words and supplementary characters", () => {
  assert.equal(cpLength("🐈手"), 2);
  assert.deepEqual(tokenRanges(p.tokens)[1], { start: 1, end: 2 });
  const a = wordSelection(p, 0, 1), b = wordSelection(p, 0, 8);
  assert.equal(cpSlice(p.text, b.start, b.end), "手");
  assert.notEqual(a.start, b.start);
  assert.equal(wordSelection(p, 0, 0), null);
  assert.equal(validRange("🐈手", { start: 0, end: 3 }), false);
  assert.deepEqual(splitHighlight("🐈 руку", { start: 2, end: 6 }), ["🐈 ", "руку", ""]);
});

test("sentence request rebases the selected occurrence after whitespace and another sentence", () => {
  const sel = wordSelection(p, 0, 8);
  const req = sentenceRequest(p, sel, "ja", "ru");
  assert.equal(req.text, "問題を解決する手がある。");
  assert.deepEqual(relativeSelection(req, p, sel), { start: 7, end: 8 });
  assert.equal("explain" in req, false);
  const input = makeContextInput(req, p, sel, "ja", translation("Есть способ решить проблему."));
  assert.equal(input.source_start, 7);
  assert.equal(input.source_end, 8);
  assert.equal(input.alignment, null);
  assert.equal(input.mode, "alignment");
});

test("same text in another paragraph is not a valid translation origin", () => {
  const sel = wordSelection(p, 1, 8);
  const req = sentenceRequest(p, wordSelection(p, 0, 8), "ja", "ru");
  assert.equal(relativeSelection(req, p, sel), null);
  assert.equal(makeContextInput(req, p, sel, "ja", translation("способ")), null);
});

test("stale tokenizer stream and bad range cannot guess an occurrence", () => {
  assert.equal(wordSelection({ ...p, text: "変更" }, 0, 1), null);
  assert.equal(phraseSelection(p, { pi: 0, start: -1, end: 3 }), null);
  assert.equal(rangeRequest(p, { pi: 0, start: 1.5, end: 4 }, "x", "ru"), null);
});

test("phrase boundaries support exact morphemes but not arbitrary substrings or punctuation", () => {
  const q = para([w("雨"), w("が"), w("降っていた", ["降っ", "て", "い", "た"]), x("。"), w("雨")]);
  assert.deepEqual(phraseSelection(q, { pi: 2, start: 4, end: 7 }), { pi: 2, start: 4, end: 7, kind: "phrase" });
  assert.equal(phraseSelection(q, { pi: 2, start: 3, end: 6 }), null);
  assert.equal(phraseSelection(q, { pi: 2, start: 4, end: 9 }), null);
});

test("trimmed request preserves origin and can reuse an aligned paragraph", () => {
  const q = para([x("  "), w("手"), w("を"), w("上げた"), x("。 ")]);
  const sel = wordSelection(q, 4, 1);
  const req = rangeRequest(q, { pi: 4, start: 0, end: cpLength(q.text) }, "Абзац", "ru");
  assert.equal(req.text, "手を上げた。");
  assert.deepEqual(req.origin, { pi: 4, start: 2, end: 8 });
  assert.equal(relativeSelection(req, q, sel).start, 0);
  const sentence = sentenceRequest(q, sel, "ja", "ru");
  assert.equal(reuseTranslation(req, translation("Он поднял руку."), sentence, q, sel, "ja"), true);
  const longSel = wordSelection(p, 0, 8);
  const longSentence = sentenceRequest(p, longSel, "ja", "ru");
  const longReq = rangeRequest(p, { pi: 0, start: 0, end: cpLength(p.text) }, "Абзац", "ru");
  const out = translation("Кошка. Есть способ решить проблему.");
  assert.equal(reuseTranslation(longReq, out, longSentence, p, longSel, "ja"), false);
  assert.equal(reuseTranslation(longReq, { ...out, alignment: alignment() }, longSentence, p, longSel, "ja"), true);
  const partial = rangeRequest(p, longSel, "Выделенное", "ru");
  assert.equal(reuseTranslation(partial, { ...out, alignment: alignment() }, longSentence, p, longSel, "ja"), false);
});

test("valid suggestion uses actual target offset including emoji and candidate index", () => {
  const result = resultFor();
  assert.equal(responseMatchesInput(direct, result), true);
  const match = suggestedMatch(direct, result);
  assert.equal(match.span.start, 12);
  assert.deepEqual(splitHighlight(direct.translation, match.span), ["🐈 Он поднял ", "руку", "."]);
  assert.equal(match.candidate.gloss, "hand; arm");
  result.word_alignment.suggested_candidate_index = 99;
  assert.equal(suggestedMatch(direct, result).candidate, null);
});

test("ambiguous response never promotes the first span or lexical leader", () => {
  const result = resultFor();
  result.status = "ambiguous";
  result.word_alignment.status = "ambiguous";
  assert.equal(suggestedMatch(direct, result), null);
});

test("reject malformed or stale source and target coordinates", () => {
  for (const change of [
    r => { r.context.occurrence.start = 1; },
    r => { r.context.occurrence.token.s = "別"; },
    r => { r.context.source_text = "other"; },
    r => { r.word_alignment.suggested_span.start++; },
    r => { r.word_alignment.suggested_span.end = 100; },
    r => { r.context.target.scope = "multiple_sentences"; },
    r => { r.context.target.text = "other"; },
    r => { r.context.target.lang = "en"; },
  ]) {
    const result = resultFor();
    change(result);
    assert.equal(suggestedMatch(direct, result), null);
  }
});

test("phrase suggestions cannot be promoted to a dictionary sense", () => {
  const input = { ...direct, source_kind: "phrase" };
  const result = resultFor(input);
  assert.equal(suggestedMatch(input, result).candidate, null);
});

test("context cache is bounded, keyed by complete request and does not cache transient responses", () => {
  const cache = new ContextCache(2);
  const a = { ...direct }, b = { ...direct, translation: "Он поднял руку." },
    c = { ...direct, translation: "Друг поднял руку." };
  cache.put(a, resultFor(a)); cache.put(b, resultFor(b));
  assert.ok(cache.get(a));
  cache.put(c, resultFor(c));
  assert.equal(cache.get(b), undefined);
  assert.ok(cache.get(a));
  const failed = { ...resultFor(b), status: "unresolved", reason: "embedding_busy" };
  cache.put(b, failed);
  assert.equal(cache.get(b), undefined);
  assert.equal(cache.get({ ...a, source_start: 1 }), undefined);
});

test("API bounds prevent expensive invalid requests", () => {
  const sel = wordSelection(p, 0, 8), req = sentenceRequest(p, sel, "ja", "ru");
  assert.equal(makeContextInput(req, p, sel, "ja", translation("x".repeat(4001))), null);
  assert.equal(makeContextInput(req, p, sel, "ja", translation(" ")), null);
  const huge = para([w("手".repeat(201))]);
  assert.equal(wordSelection(huge, 0, 0), null);
});

test("translation requests carry the selected pair, with strict response validation", () => {
  const sel = wordSelection(p, 0, 8);
  const req = sentenceRequest(p, sel, "ja", "en");
  assert.equal(req.targetLang, "en");
  const out = translation("There is a way to solve the problem.", "en");
  const input = makeContextInput(req, p, sel, "ja", out);
  assert.equal(input.target_lang, "en");
  assert.equal(input.source_start, 7);
  for (const bad of [translation(out.translation, "ru"), translation(out.translation, "en", "ko"),
                     { translation: out.translation }, { ...out, translation: null }]) {
    assert.equal(translationMatchesLanguage(bad, "ja", "en"), false);
    assert.equal(makeContextInput(req, p, sel, "ja", bad), null);
  }
  assert.equal(translationMatchesLanguage(out, "ja", "en"), true);
});

test("paragraph reuse requires the same target language and compatible alignment", () => {
  const sel = wordSelection(p, 0, 8);
  const en = sentenceRequest(p, sel, "ja", "en");
  const req = rangeRequest(p, { pi: 0, start: 0, end: cpLength(p.text) }, "Абзац", "en");
  const out = { ...translation("The cat. There is a way.", "en"), alignment: alignment("en") };
  assert.equal(reuseTranslation(req, out, en, p, sel, "ja"), true);
  assert.equal(reuseTranslation({ ...req, targetLang: "ru" }, out, en, p, sel, "ja"), false);
  for (const bad of [alignment("ru"), alignment("en", "ko"), { ...alignment("en"), offset_encoding: "utf16" }]) {
    const wrong = { ...out, alignment: bad };
    assert.equal(makeContextInput(req, p, sel, "ja", wrong).alignment, null);
    assert.equal(reuseTranslation(req, wrong, en, p, sel, "ja"), false);
    // Exact sentence is still usable without the foreign alignment.
    assert.equal(reuseTranslation(en, wrong, en, p, sel, "ja"), true);
  }
});

test("Korean to English exact sentence remains usable without sentence alignment", () => {
  const q = para([w("손을"), x(" "), w("들었다"), x(".")]);
  const sel = wordSelection(q, 0, 0);
  const req = sentenceRequest(q, sel, "ko", "en");
  const out = translation("He raised his hand.", "en", "ko");
  assert.equal(reuseTranslation(req, out, req, q, sel, "ko"), true);
  const input = makeContextInput(req, q, sel, "ko", out);
  assert.equal(input.lang, "ko");
  assert.equal(input.target_lang, "en");
  assert.equal(input.alignment, null);
});

test("cache separates target languages even when translated strings are identical", () => {
  const cache = new ContextCache();
  const a = { ...direct, translation: "OK" }, b = { ...a, target_lang: "en" };
  const ambiguous = { ...resultFor(a), status: "ambiguous" };
  cache.put(a, ambiguous);
  assert.ok(cache.get(a));
  assert.equal(cache.get(b), undefined);
  assert.equal(responseMatchesInput(b, ambiguous), false);
  cache.put(b, ambiguous);
  assert.equal(cache.get(b), undefined);
  const valid = { ...resultFor(b), status: "ambiguous" };
  cache.put(b, valid);
  assert.ok(cache.get(b));
  const missing = { ...valid, status: "unresolved", context: { ...valid.context, target: null } };
  assert.equal(responseMatchesInput(b, missing), true);
});

test("English suggestion must match language, text, and exact target offsets", () => {
  const input = { ...direct, target_lang: "en", translation: "🐈 He raised his hand." };
  const result = resultFor(input);
  assert.equal(suggestedMatch(input, result).span.text, "hand");
  assert.deepEqual(splitHighlight(input.translation, suggestedMatch(input, result).span), ["🐈 He raised his ", "hand", "."]);
  result.context.target.lang = "ru";
  assert.equal(responseMatchesInput(input, result), false);
  assert.equal(suggestedMatch(input, result), null);
});

test("English sentences use exact server ranges including abbreviations and astral characters", () => {
  const q = para([x("🐈 "), w("Dr."), x(" "), w("Smith"), x(" "), w("arrived"), x(". "), w("He"), x(" "), w("left"), x(".")]);
  const first = "🐈 Dr. Smith arrived.";
  const next = "He left.";
  q.sentences = [{index: 0, text: first, start: 0, end: cpLength(first)},
                 {index: 1, text: next, start: cpLength(first)+1, end: cpLength(q.text)}];
  const selection = wordSelection(q, 4, 3);
  const req = sentenceRequest(q, selection, "en", "ru");
  assert.equal(req.text, first);
  assert.deepEqual(req.origin, {pi:4, start:0, end:cpLength(first)});
  assert.equal(sentenceRequest(q, wordSelection(q,4,9), "en", "ru").text, next);
  assert.equal(sentenceRequest({...q,sentences:undefined},selection,"en","ru"),null);
  assert.equal(sentenceRequest({...q,sentences:[{...q.sentences[0],end:cpLength(first)-1},q.sentences[1]]},selection,"en","ru"),null);
  assert.equal(makeContextInput({...req,targetLang:"ja"},q,selection,"en",translation("スミス博士が到着した。","ja","en")),null);
  assert.equal(makeContextInput(req,q,selection,"en",translation("Доктор Смит прибыл.","ru","en")).source_start,6);
});

test("Russian source uses server ranges, defaults to English context, and rejects JA/KO alignment", () => {
  const q = para([x("🐈 "), w("г"), x(". "), w("Москва"), x(". "), w("Дети"), x(" "), w("читали"), x(" "), w("книгу"), x(".")]);
  const first = "🐈 г. Москва.", second = "Дети читали книгу.";
  q.sentences = [{index:0,start:0,end:cpLength(first),text:first},
    {index:1,start:cpLength(first)+1,end:cpLength(q.text),text:second}];
  const selection = wordSelection(q, 4, 3);
  const req = sentenceRequest(q, selection, "ru", "en");
  assert.equal(req.text, first);
  assert.equal(sentenceRequest(q,wordSelection(q,4,7),"ru","en").text,second);
  assert.equal(sentenceRequest({...q,sentences:undefined},selection,"ru","en"),null);
  const input = makeContextInput(req,q,selection,"ru",translation("City of Moscow.","en","ru"));
  assert.equal(input.source_start,5);
  assert.equal(input.target_lang,"en");
  for (const target of ["ja","ko"]) {
    assert.equal(makeContextInput({...req,targetLang:target},q,selection,"ru",translation("test",target,"ru")),null);
  }
  assert.equal(makeContextInput(req,q,selection,"ru",translation("test","en","ja")),null);
});

test("word meanings page validates pair, index, complete count and exact word identity", async () => {
  const source = await readFile(new URL("../src/wordMeanings.ts", import.meta.url), "utf8");
  const { outputText } = ts.transpileModule(source, { compilerOptions: {module: ts.ModuleKind.ESNext} });
  const {validMeaningsPage} = await import("data:text/javascript;base64,"+Buffer.from(outputText).toString("base64"));
  const words = Array.from({length: 34}, (_, i) => ({surface:"手"+i, lemma:"手"}));
  const result = {source_lang:"ja",target_lang:"en",offset:0,total:34,next_offset:32,
    words:words.slice(0,32).map((w,index)=>({...w,index,text:"hand",lang:"en",kind:"dictionary",source:"dictionary"}))};
  assert.equal(validMeaningsPage(result,words,"ja","en",0),true);
  assert.equal(validMeaningsPage(result,words,"ja","ru",0),false);
  assert.equal(validMeaningsPage({...result,total:35},words,"ja","en",0),false);
  assert.equal(validMeaningsPage({...result,next_offset:0},words,"ja","en",0),false);
  assert.equal(validMeaningsPage({...result,words:result.words.slice(1)},words,"ja","en",0),false);
  assert.equal(validMeaningsPage({...result,words:[{...result.words[0],surface:"無関係"},...result.words.slice(1)]},words,"ja","en",0),false);
  assert.equal(validMeaningsPage({...result,words:[{...result.words[0],lang:"ru"},...result.words.slice(1)]},words,"ja","en",0),false);
  const tail={...result,offset:32,next_offset:null,words:words.slice(32).map((w,i)=>({...w,index:32+i,text:null,lang:null,kind:"unavailable",source:null}))};
  assert.equal(validMeaningsPage(tail,words,"ja","en",32),true);
});

test("context gloss hides excluded import alternatives without mutating raw evidence", () => {
  const result = resultFor();
  const assessment = result.lexical.assessments[0];
  assessment.candidate = { gloss: "кни́га; заброни́ровать", gloss_lang: "ru", reading_match: "unknown" };
  assessment.excluded_alternatives = ["заброни́ровать"];
  assert.equal(suggestedMatch(direct, result).candidate.gloss, "кни́га");
  assert.equal(assessment.candidate.gloss, "кни́га; заброни́ровать");
});

test("dictionary display respects explicit exclusions only", () => {
  assert.equal(displayGloss("кни́га; заброни́ровать", ["заброни́ровать"]), "кни́га");
  assert.equal(displayGloss("книга; забронировать"), "книга; забронировать");
});

test("dictionary cards require exact source, target, surface and actual value language", () => {
  const card = {kind:"word", source_lang:"ru", target_lang:"ja", title:"книгу", translation:"本", translation_lang:"ja"};
  assert.equal(lookupMatchesLanguage(card,"ru","ja","книгу"), true);
  assert.equal(lookupMatchesLanguage(card,"ru","ko","книгу"), false);
  assert.equal(lookupMatchesLanguage(card,"ru","ja","книга"), false);
  assert.equal(lookupMatchesLanguage({...card,translation_lang:"en"},"ru","ja","книгу"), false);
  assert.equal(lookupMatchesLanguage({...card,translation:null,translation_lang:null},"ru","ja","книгу"), true);
  assert.equal(canSaveLookup(card,"ru","ja","книгу"), true);
  assert.equal(canSaveLookup({...card,target_lang:"en",translation:"book",translation_lang:"en"},"ru","en","книгу"), true);
  const name = {kind:"name",source_lang:"ko",target_lang:"en",title:"라쇼몬",translation:"Расёмон",translation_lang:"ru"};
  assert.equal(lookupMatchesLanguage(name,"ko","en","라쇼몬"), true);
  assert.equal(canSaveLookup(name,"ko","en","라쇼몬"), true);
  const grammar = {kind:"grammar",source_lang:"en",target_lang:"ru",title:"The",translation:null,translation_lang:null};
  assert.equal(lookupMatchesLanguage(grammar,"en","ru","The"), true);
  assert.equal(canSaveLookup(grammar,"en","ru","The"), false);
});

test("saving uses only the current declared word value and its actual language", () => {
  const token={s:"книгу",l:"книга",t:"w"};
  const card={kind:"word",source_lang:"ru",target_lang:"ja",title:token.s,lemma:token.l,
    translation:"本",translation_lang:"ja",source:"dictionary",trust:"dictionary",
    supplemental_glosses:[{lang:"en",values:["book"]}]};
  const save=makeVocabSave(card,"ru","ja",token,"Я читаю книгу.",7);
  assert.deepEqual(save,{lang:"ru",target_lang:"ja",word:"книга",surface:"книгу",reading:null,
    translation:"本",translation_lang:"ja",kind:"word",source:"dictionary",trust:"dictionary",
    context:"Я читаю книгу.",book_id:7});
  assert.equal(makeVocabSave(card,"ru","en",token,"",7),null);
  assert.equal(makeVocabSave({...card,translation_lang:"en"},"ru","ja",token,"",7),null);
  assert.equal(makeVocabSave({...card,translation:null,translation_lang:null},"ru","ja",token,"",7).translation,null);
  const name={...card,kind:"name",source_lang:"ko",target_lang:"en",title:"라쇼몬",lemma:"라쇼몬",
    translation:"Расёмон",translation_lang:"ru"};
  const nameSave=makeVocabSave(name,"ko","en",{s:"라쇼몬",t:"w"},"",7);
  assert.equal(nameSave.target_lang,"en");
  assert.equal(nameSave.translation_lang,"ru");
  assert.equal(nameSave.kind,"name");
  const grammar={...card,kind:"grammar",translation:null,translation_lang:null};
  assert.equal(makeVocabSave(grammar,"ru","ja",token,"",7),null);
});

test("saved state is isolated per target language and exact lemma", () => {
  const keys=[{word:"手",target_lang:"ru"},{word:"本",target_lang:"en"},{word:"手",target_lang:"en"}];
  assert.deepEqual([...vocabSavedWords(keys,"ru")],["手"]);
  assert.deepEqual([...vocabSavedWords(keys,"en")],["本","手"]);
  assert.equal(vocabSavedWords(keys,"ja").size,0);
  assert.notEqual(vocabKey("手","ru"),vocabKey("手","en"));
});
