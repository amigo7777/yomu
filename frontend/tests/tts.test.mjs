import test from "node:test";
import assert from "node:assert/strict";
import { readFile } from "node:fs/promises";
import ts from "typescript";

async function load(path) {
  const input = await readFile(new URL(path, import.meta.url), "utf8");
  const { outputText } = ts.transpileModule(input, {
    compilerOptions: { target: ts.ScriptTarget.ES2020, module: ts.ModuleKind.ESNext },
  });
  return import("data:text/javascript;base64," + Buffer.from(outputText).toString("base64"));
}
const { SpeechManager, chooseVoice, voicesFor, spokenWord, loadSettings, MAX_SPEECH_LENGTH } = await load("../src/tts/speech.ts");
const { createBrowserProvider } = await load("../src/tts/browser.ts");

const voice = (id, lang, isDefault = false) => ({ id, lang, name: id, isDefault });
const ja = voice("ja", "ja-JP"), ja2 = voice("ja2", "ja-JP", true),
  en = voice("en", "en-GB"), enUs = voice("en-US", "en-US"), ko = voice("ko", "ko-KR"), ru = voice("ru", "ru-RU");

class FakeProvider {
  rows = [ja, ja2, en, enUs, ko, ru];
  requests = [];
  cancels = 0;
  voices() { return this.rows; }
  onVoicesChanged(fn) { this.listener = fn; return () => { this.listener = null; }; }
  speak(text, voice, rate, callbacks) { this.requests.push({text, voice, rate, callbacks}); }
  stop() { this.cancels++; this.requests.at(-1)?.callbacks.error(); }
}
function setup() {
  const provider = new FakeProvider();
  const values = new Map();
  const storage = { getItem: key => values.get(key) ?? null, setItem: (key, value) => values.set(key, value) };
  const manager = new SpeechManager(provider, storage);
  manager.connect();
  return { provider, manager, storage };
}

test("choose supported exact base languages and prefer saved/local region, never wrong language", () => {
  const voices = [en, enUs, ko, ja, ja2, ru, voice("fake", "japanese")];
  assert.equal(chooseVoice(voices,"ja"), ja2);
  assert.equal(chooseVoice(voices,"ja","ja"), ja);
  assert.equal(chooseVoice(voices,"ja","ru"), ja2);
  assert.equal(chooseVoice([en,ko],"ru"), null);
  assert.equal(chooseVoice(voices,"en"), enUs);
  assert.equal(chooseVoice([en],"en"), en);
  assert.deepEqual(voicesFor(voices,"ko"), [ko]);
});

test("only exact-form Japanese kana readings replace source text", () => {
  assert.equal(spokenWord("ja","手","手","て"),"て");
  assert.equal(spokenWord("ja","読む","読んだ","よんだ"),"読む");
  assert.equal(spokenWord("ja","学校","学校","ｶﾞｯｺｳ"),"ガッコウ");
  assert.equal(spokenWord("ja","静か","静か","shizuka"),"静か");
  assert.equal(spokenWord("ja","東京","東京","Токио"),"東京");
  assert.equal(spokenWord("ja","生","生","生"),"生");
  assert.equal(spokenWord("ko","책","책","chaek"),"책");
  assert.equal(spokenWord("ru","книга","книга","kniga"),"книга");
  assert.equal(spokenWord("en","read","read","ri:d"),"read");
});

test("one active owner, stale native callbacks and same-text ownership", () => {
  const { manager, provider } = setup();
  manager.toggle("a","ja","手");
  assert.equal(provider.requests.length,1);
  assert.equal(manager.getSnapshot().active,"a");
  manager.toggle("b","ja","手");
  assert.equal(provider.cancels,1);
  assert.equal(manager.getSnapshot().active,"b");
  provider.requests[0].callbacks.end();
  provider.requests[0].callbacks.error();
  manager.stop("a");
  assert.equal(manager.getSnapshot().active,"b");
  assert.equal(manager.getSnapshot().error,null);
  manager.toggle("b","ja","手");
  assert.equal(manager.getSnapshot().active,null);
  assert.equal(provider.cancels,2);
  assert.equal(manager.getSnapshot().error,null);
});

test("natural end and errors permit retry; stale error does not clear a new request", () => {
  const { manager, provider } = setup();
  manager.toggle("a","ko","책");
  provider.requests[0].callbacks.error();
  assert.equal(manager.getSnapshot().error.owner,"a");
  manager.toggle("a","ko","책");
  provider.requests[0].callbacks.error();
  assert.equal(manager.getSnapshot().active,"a");
  provider.requests[1].callbacks.end();
  assert.equal(manager.getSnapshot().active,null);
  assert.equal(manager.getSnapshot().error,null);
});

test("refresh asynchronously loaded voices and refuse missing/unsupported language, empty or overlong text", () => {
  const { manager, provider } = setup();
  provider.rows = [en];
  provider.listener();
  manager.toggle("a","ja","猫");
  assert.equal(provider.requests.length,0);
  assert.match(manager.getSnapshot().error.message,/Нет локального голоса/);
  provider.rows = [ja];
  provider.listener();
  assert.deepEqual(manager.getSnapshot().voices,[ja]);
  manager.toggle("a","ja","猫");
  assert.equal(provider.requests[0].voice,ja);
  manager.stop("a");
  for (const text of [" ", "🐈".repeat(MAX_SPEECH_LENGTH+1)]) {
    manager.toggle("a","ja",text);
    assert.match(manager.getSnapshot().error.message,/фрагмент/);
  }
  assert.equal(provider.requests.length,1);
  const unsupported = new SpeechManager(null);
  unsupported.toggle("a","ja","猫");
  assert.match(unsupported.getSnapshot().error.message,/не поддерживает/);
});

test("preferences are per language, persist and change only to compatible voices, speed is bounded", () => {
  const { manager, provider, storage } = setup();
  manager.setVoice("ja","ja");
  manager.setVoice("ja","ru");
  manager.setVoice("en","en");
  manager.setRate(0.7);
  manager.toggle("a","ja","猫");
  assert.deepEqual([provider.requests[0].voice.id,provider.requests[0].rate],["ja",0.7]);
  manager.setRate(99);
  assert.equal(manager.getSnapshot().settings.rate,0.7);
  manager.setRate(1.2);
  assert.equal(manager.getSnapshot().active,null);
  const restored = new SpeechManager(provider, storage);
  assert.deepEqual(restored.getSnapshot().settings,{rate:1.2,voiceIds:{ja:"ja",en:"en"}});
  restored.connect();
  restored.setVoice("ja","");
  assert.deepEqual(restored.getSnapshot().settings.voiceIds,{en:"en"});
  assert.deepEqual(loadSettings({getItem:()=>"{",setItem(){}}),{rate:1,voiceIds:{}});
  assert.deepEqual(loadSettings({getItem:()=>JSON.stringify({rate:50,voiceIds:{ko:42,ja:"ja",fr:"x"}}),setItem(){}}),
    {rate:1,voiceIds:{ja:"ja"}});
});

test("browser adapter never returns or uses remote voices and sets explicit voice, lang and rate", () => {
  const local = {voiceURI:"jp",name:"Japanese",lang:"ja-JP",localService:true,default:false};
  const remote = {voiceURI:"remote",name:"Cloud",lang:"ja-JP",localService:false,default:true};
  let voices = [remote,local], spoken, listener, cancelled = false;
  const synth = {
    getVoices:()=>voices, speak:u=>{spoken=u;}, cancel:()=>{cancelled=true;},
    addEventListener:(event,fn)=>{assert.equal(event,"voiceschanged"); listener=fn;},
    removeEventListener:(event,fn)=>{assert.equal(fn,listener);listener=null;}
  };
  class Utterance { constructor(text){this.text=text;} }
  const provider = createBrowserProvider({speechSynthesis:synth,SpeechSynthesisUtterance:Utterance});
  const manager = new SpeechManager(provider);
  const disconnect = manager.connect();
  assert.equal(manager.getSnapshot().voices.length,1);
  assert.equal(manager.getSnapshot().voices[0].name,"Japanese");
  manager.toggle("a","ja","猫");
  assert.deepEqual([spoken.text,spoken.voice,spoken.lang,spoken.rate],["猫",local,"ja-JP",1]);
  manager.stop("a");
  assert.equal(cancelled,true);
  voices = [remote];
  listener();
  manager.toggle("b","ja","犬");
  assert.equal(manager.getSnapshot().active,null);
  assert.match(manager.getSnapshot().error.message,/Нет локального голоса/);
  assert.equal(spoken.text,"猫");
  assert.throws(()=>provider.speak("犬",{id:JSON.stringify(["remote","ja-JP"]),lang:"ja-JP"},1,{end(){},error(){}}));
  disconnect();
  assert.equal(listener,null);
});

test("provider disappearance and thrown synth failure are safe", () => {
  const { manager, provider } = setup();
  provider.speak = () => { throw new Error("failed"); };
  manager.toggle("a","ru","книга");
  assert.match(manager.getSnapshot().error.message,/Не удалось начать/);
  assert.equal(manager.getSnapshot().active,null);
  assert.equal(createBrowserProvider({}),null);
});
