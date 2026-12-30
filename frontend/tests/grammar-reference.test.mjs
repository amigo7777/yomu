import test from "node:test";
import assert from "node:assert/strict";
import { readFile } from "node:fs/promises";
import ts from "typescript";
const source = await readFile(new URL("../src/grammarReference.ts", import.meta.url), "utf8");
const {outputText} = ts.transpileModule(source, {compilerOptions:{target:ts.ScriptTarget.ES2020,module:ts.ModuleKind.ESNext}});
const {grammarUrl, resolveGrammarEntry, filterGrammar} = await import("data:text/javascript;base64,"+Buffer.from(outputText).toString("base64"));

const entries = [
  {reference_id:"item:な", title:"な — запрет", explanation:"Конечная частица", aliases:["な"], pattern_ids:[], kind:"particle", level:"N4", examples:[{src:"行くな。",ru:"Не ходи."}]},
  {reference_id:"item:な@助動詞", title:"な — определительная форма связки", explanation:"Перед существительным", aliases:["な@助動詞"], pattern_ids:[], kind:"auxiliary", level:"N5", examples:[{src:"静かな谷",ru:"Тихая долина"}]},
  {reference_id:"pattern:aspect", title:"ている / ています", explanation:"Действие или состояние", aliases:["ていた","でいた","ています","でいます","ていませんでした","でいませんでした"], pattern_ids:["aspect","aspect_past","aspect_negative","aspect_past_negative"], kind:"pattern", level:null, examples:[{src:"雨が降っていた。",ru:"Шёл дождь."}]},
  {reference_id:"pattern:en_passive", title:"Passive Voice", explanation:"Страдательный залог", aliases:[], pattern_ids:["en_past_simple_passive"], kind:"pattern", level:null, examples:[]},
];

test("reference URLs preserve tagged homograph keys and language", () => {
  const url = new URL(grammarUrl("ja","item:な@助動詞"), "https://example.test");
  assert.equal(url.pathname, "/grammar");
  assert.equal(url.searchParams.get("lang"), "ja");
  assert.equal(url.searchParams.get("entry"), "item:な@助動詞");
  assert.equal(new URL(grammarUrl("ko"),url).searchParams.has("entry"), false);
});

test("exact item and explicit pattern alias resolution; unknown IDs abstain", () => {
  assert.equal(resolveGrammarEntry(entries,"item:な"),entries[0]);
  assert.equal(resolveGrammarEntry(entries,"item:な@助動詞"),entries[1]);
  assert.equal(resolveGrammarEntry(entries,"pattern:aspect_past"),entries[2]);
  assert.equal(resolveGrammarEntry(entries,"pattern:en_past_simple_passive"),entries[3]);
  assert.equal(resolveGrammarEntry(entries,"item:な@unknown"),undefined);
  assert.equal(resolveGrammarEntry(entries,"pattern:aspect"),entries[2]);
  assert.equal(resolveGrammarEntry(entries,"pattern:aspect_negative"),entries[2]);
  assert.equal(resolveGrammarEntry(entries,"pattern:aspect_past_negative"),entries[2]);
  assert.equal(resolveGrammarEntry(entries,"pattern:aspect_unknown"),undefined);
  assert.equal(resolveGrammarEntry(entries,null),undefined);
});

test("case-insensitive Unicode search and independent category/level filters", () => {
  assert.deepEqual(filterGrammar(entries,"ТИХАЯ долина","",""),[entries[1]]);
  assert.deepEqual(filterGrammar(entries,"でいた","","none"),[entries[2]]);
  assert.deepEqual(filterGrammar(entries,"な","auxiliary","N5"),[entries[1]]);
  assert.deepEqual(filterGrammar(entries,"な","auxiliary","N4"),[]);
  assert.deepEqual(filterGrammar(entries,"ＰＡＳＳＩＶＥ","",""),[entries[3]]);
  assert.deepEqual(filterGrammar(entries,"","",""),entries);
});


test("search finds polite and negative Japanese variants with or without a tilde", () => {
  for (const q of ["ています", "〜ています", "～ています", "~ています", "でいます", "ていませんでした", "〜でいませんでした"]) {
    assert.deepEqual(filterGrammar(entries,q,"pattern",""),[entries[2]]);
  }
});
