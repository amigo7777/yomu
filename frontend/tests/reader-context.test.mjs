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
  responseMatchesInput, suggestedMatch, splitHighlight, ContextCache,
} = await import("data:text/javascript;base64," + Buffer.from(outputText).toString("base64"));

const w = (s, m) => ({ s, t: "w", l: s, ...(m ? { m: m.map(f => ({ f })) } : {}) });
const x = s => ({ s, t: "x" });
const para = tokens => ({ idx: 4, text: tokens.map(t => t.s).join(""), tokens });
const p = para([x("🐈"), w("手"), w("を"), w("上げた"), x("。 "), w("問題"), w("を"), w("解決する"),
                w("手"), w("が"), w("ある"), x("。")]);
const translation = text => ({ translation: text });
const direct = { lang: "ja", text: "手を上げた。", source_start: 0, source_end: 1,
  source_kind: "word", offset_encoding: "unicode_codepoint", translation: "🐈 Он поднял руку.",
  target_lang: "ru", alignment: null, mode: "alignment" };
function resultFor(input = direct) {
  const target = input.translation, start = cpLength(target.slice(0, target.indexOf("руку")));
  return {
    offset_encoding: "unicode_codepoint", source_kind: input.source_kind, mode: "alignment",
    status: "suggested", reason: "span_threshold_and_margin_met",
    context: { source_lang: input.lang, source_text: input.text, source_start: 0, source_end: cpLength(input.text),
      occurrence: { start: input.source_start, end: input.source_end, token: { s: cpSlice(input.text, input.source_start, input.source_end) } },
      target_status: "available", target: { lang: "ru", text: target, start: 0, end: cpLength(target), scope: "single_sentence" } },
    lexical: { assessments: [{ candidate: { gloss: "hand; arm", gloss_lang: "en", reading_match: "match" } }] },
    word_alignment: { status: "suggested", suggested_span: { start, end: start+4, text: "руку" }, suggested_candidate_index: 0 },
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
  const req = sentenceRequest(p, sel, "ja", false);
  assert.equal(req.text, "問題を解決する手がある。");
  assert.deepEqual(relativeSelection(req, p, sel), { start: 7, end: 8 });
  assert.equal(req.explain, false);
  const input = makeContextInput(req, p, sel, "ja", translation("Есть способ решить проблему."));
  assert.equal(input.source_start, 7);
  assert.equal(input.source_end, 8);
  assert.equal(input.alignment, null);
  assert.equal(input.mode, "alignment");
});

test("same text in another paragraph is not a valid translation origin", () => {
  const sel = wordSelection(p, 1, 8);
  const req = sentenceRequest(p, wordSelection(p, 0, 8), "ja", false);
  assert.equal(relativeSelection(req, p, sel), null);
  assert.equal(makeContextInput(req, p, sel, "ja", translation("способ")), null);
});

test("stale tokenizer stream and bad range cannot guess an occurrence", () => {
  assert.equal(wordSelection({ ...p, text: "変更" }, 0, 1), null);
  assert.equal(phraseSelection(p, { pi: 0, start: -1, end: 3 }), null);
  assert.equal(rangeRequest(p, { pi: 0, start: 1.5, end: 4 }, "x", false), null);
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
  const req = rangeRequest(q, { pi: 4, start: 0, end: cpLength(q.text) }, "Абзац", true);
  assert.equal(req.text, "手を上げた。");
  assert.deepEqual(req.origin, { pi: 4, start: 2, end: 8 });
  assert.equal(relativeSelection(req, q, sel).start, 0);
  const sentence = sentenceRequest(q, sel, "ja", false);
  assert.equal(reuseTranslation(req, translation("Он поднял руку."), sentence, q, sel, "ja"), true);
  const longSel = wordSelection(p, 0, 8);
  const longSentence = sentenceRequest(p, longSel, "ja", false);
  const longReq = rangeRequest(p, { pi: 0, start: 0, end: cpLength(p.text) }, "Абзац", true);
  const out = translation("Кошка. Есть способ решить проблему.");
  assert.equal(reuseTranslation(longReq, out, longSentence, p, longSel, "ja"), false);
  assert.equal(reuseTranslation(longReq, { ...out, alignment: {} }, longSentence, p, longSel, "ja"), true);
  const partial = rangeRequest(p, longSel, "Выделенное", true);
  assert.equal(reuseTranslation(partial, { ...out, alignment: {} }, longSentence, p, longSel, "ja"), false);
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
  const sel = wordSelection(p, 0, 8), req = sentenceRequest(p, sel, "ja", false);
  assert.equal(makeContextInput(req, p, sel, "ja", translation("x".repeat(4001))), null);
  assert.equal(makeContextInput(req, p, sel, "ja", translation(" ")), null);
  const huge = para([w("手".repeat(201))]);
  assert.equal(wordSelection(huge, 0, 0), null);
});
