// Optional browser regression: npm install --no-save --package-lock=false playwright
// npx playwright install chromium; npm run test:browser
const { chromium } = require('playwright');
const assert = require('node:assert/strict');
const path = require('node:path');
const fs = require('node:fs');
const w = (s,l=s) => ({s,t:'w',l,r:'て',ro:'te',p:'名詞',pl:'существительное'});
const x = s => ({s,t:'x'});
const hand = '手を上げた。', method = '問題を解決する手がある。';
const rain = '雨が降っていた。', rainRu = 'Шёл дождь.';
const handRu = 'Он поднял руку.', methodRu = 'Есть способ решить проблему.';
const toks1 = [w('手'),w('を'),w('上げた','上げる'),x('。')];
const toks2 = [w('問題'),w('を'),w('解決する','解決する'),w('手'),w('が'),w('ある'),x('。')];
const para = (idx,tokens) => ({idx,text:tokens.map(t=>t.s).join(''),tokens});
const paras = [para(0,[...toks1,...toks2]),para(1,[x('🐈'),...toks1]),para(2,[w('手'),w('と'),w('手'),w('を'),w('合わせた'),x('。')]),para(3,[w('雨'),w('が'),w('降っていた','降る'),x('。')])];
const len = s => Array.from(s).length;
const sub = (s,a,b) => Array.from(s).slice(a,b).join('');
const baseOut = {source:'madlad',level:'N5',notes:[],tip:'',explained:false,words:[]};
const book = {id:1,title:'Проверка контекстного Reader',lang:'ja',visibility:'private',status:'ready',error:null,paragraphs_count:4,is_owner:false,created_at:'2026-12-17'};
const card = {kind:'word',source:'dict',trust:'dictionary',title:'手',lemma:'手',reading:'て',romanization:'te',pos:'существительное',translation:'рука',level:'N5',grammar:null,name:null,entries:[{headword:'手',reading:'て',en:['hand; arm'],ru:['рука'],level:'N5'}],parts:[],kanji:[],notice:null};
function segments() {
 const a=len(hand),b=len(handRu)+1;
 return {source_lang:'ja',target_lang:'ru',offset_encoding:'unicode_codepoint',
 source_segments:[{index:0,start:0,end:a,text:hand},{index:1,start:a,end:len(hand+method),text:method}],
 target_segments:[{index:0,start:0,end:b-1,text:handRu},{index:1,start:b,end:len(handRu+' '+methodRu),text:methodRu}],
 units:[{source_indices:[0],target_indices:[0],source_start:0,source_end:a,target_start:0,target_end:b-1,alignment_type:'1:1',status:'matched'},
 {source_indices:[1],target_indices:[1],source_start:a,source_end:len(hand+method),target_start:b,target_end:len(handRu+' '+methodRu),alignment_type:'1:1',status:'matched'}]};
}
function makeResult(b, reason=null) {
 const o=sub(b.text,b.source_start,b.source_end);
 let sourceStart=0,sourceEnd=len(b.text),targetStart=0,targetEnd=len(b.translation);
 if(b.alignment) {
   const unit=b.alignment.units.find(u=>u.source_start<=b.source_start&&b.source_end<=u.source_end);
   sourceStart=unit.source_start;sourceEnd=unit.source_end;targetStart=unit.target_start;targetEnd=unit.target_end;
 }
 const sourceText=sub(b.text,sourceStart,sourceEnd);
 const targetText=sub(b.translation,targetStart,targetEnd);
 const selected=b.source_kind==='phrase'?'решить проблему':sourceText.includes('問題')?'способ':'руку';
 const i=targetText.indexOf(selected);
 const spanStart=targetStart+len(targetText.slice(0,i));
 const status=reason ? (reason==='small_span_margin'?'ambiguous':'unresolved'):'suggested';
 return {offset_encoding:'unicode_codepoint',source_kind:b.source_kind,mode:'alignment',status,reason:reason||'span_threshold_and_margin_met',
 context:{source_lang:'ja',source_text:sourceText,source_start:sourceStart,source_end:sourceEnd,occurrence:{start:b.source_start,end:b.source_end,token:{s:o,t:'w'}},target_status:'available',
 target:{lang:'ru',text:targetText,start:targetStart,end:targetEnd,scope:'single_sentence',provenance:b.alignment?'aligned':'provided_sentence'}},
 lexical:{assessments:b.source_kind==='phrase'?[]:[{candidate:{gloss:sourceText.includes('問題')?'means; way':'hand; arm',gloss_lang:'en',reading_match:'match'}}]},
 word_alignment:{status,reason:reason||'span_threshold_and_margin_met',suggested_span:reason?null:{text:selected,start:spanStart,end:spanStart+len(selected),word_count:b.source_kind==='phrase'?2:1},suggested_candidate_index:reason||b.source_kind==='phrase'?null:0,candidate_reason:null,margin:.1}};
}
(async()=>{
 const { createServer } = await import('vite');
 const server = await createServer({ server: { host: '127.0.0.1', port: 0 } });
 await server.listen();
 let browser;
 try {
 browser=await chromium.launch({headless:true,
   ...(process.env.YOMU_BROWSER_EXECUTABLE ? {executablePath:process.env.YOMU_BROWSER_EXECUTABLE} : {})});
 const url=server.resolvedUrls.local[0];
 const screenshots=process.env.YOMU_SCREENSHOTS_DIR;
 if(screenshots) fs.mkdirSync(screenshots,{recursive:true});
 const page=await browser.newPage({viewport:{width:1280,height:850}});
 const errors=[];page.on('pageerror',e=>errors.push(String(e)));
 const calls={context:[],translate:[],lookup:[],vocab:[]};
 let nextReason=null, delayResolve=null, waitNext=false;
 await page.addInitScript(()=>localStorage.setItem('token','mock'));
 await page.route('**/api/**',async route=>{
  const req=route.request(), url=new URL(req.url()), path=url.pathname;
  const send=data=>route.fulfill({status:200,contentType:'application/json',body:JSON.stringify(data)});
  if(path==='/api/auth/me')return send({id:1,email:'test@example.com'});
  if(path==='/api/books/1')return send(book);
  if(path==='/api/books/1/paragraphs')return send(paras);
  if(path==='/api/vocab/lemmas')return send([]);
  if(path==='/api/lookup') {calls.lookup.push(req.postDataJSON());return send(card)}
  if(path==='/api/vocab'&&req.method()==='POST'){calls.vocab.push(req.postDataJSON());return send({id:1,...req.postDataJSON()})}
  if(path==='/api/translate'){
    const b=req.postDataJSON();calls.translate.push(b);
    if(b.text===rain)return send({...baseOut,translation:rainRu,
      words:[{surface:'降っていた',lemma:'降る',reading:'ふっていた',romanization:'futteita',pos:'глагол',parts:[],level:'N5'}],
      grammar_patterns:[{id:'aspect_past',pattern:'ていた',surface:'ていた',start:4,end:7,meaning:'Продолжавшееся действие или состояние в прошлом',status:'candidate'}]});
    if(b.text===hand+method)return send({...baseOut,translation:handRu+' '+methodRu,alignment:segments()});
    const t=b.text.includes('問題')?methodRu:b.text.includes('合わせた')?'Он сложил руки.':b.text.startsWith('🐈')?'🐈 '+handRu:handRu;
    return send({...baseOut,translation:t,alignment:null});
  }
  if(path==='/api/lookup/context'){
    const b=req.postDataJSON();calls.context.push(b);
    const reason=nextReason;nextReason=null;
    if(waitNext){waitNext=false;await new Promise(r=>delayResolve=r)}
    return send(makeResult(b,reason));
  }
  return route.fulfill({status:404,body:'mock unmatched '+path});
 });
  await page.goto(new URL('/books/1',url).href);
  const first=page.locator('[data-pi="0"][data-ti="0"]'), second=page.locator('[data-pi="0"][data-ti="7"]');
  const btn=()=>page.getByRole('button',{name:'Сопоставить',exact:true});
  const target=page.locator('.ru .context-target');
  const waitMark=async(text)=>{await target.waitFor();assert.equal(await target.textContent(),text)};
  const selectWord=async(el)=>{await el.click();await btn().waitFor();await page.getByRole('button',{name:'Сохранить в словарь'}).waitFor()};
  await selectWord(first);assert.equal(calls.context.length,0);assert.equal(calls.translate.length,0);
  await btn().click();await waitMark('руку');
  assert.equal(calls.translate[0].explain,false);assert.equal(calls.context[0].source_start,0);assert.equal(calls.context[0].source_end,1);
  assert.equal(await page.locator('.context-gloss').innerText(),'Предложенное словарное значение · EN\nhand; arm');
  await page.getByRole('button',{name:'Сохранить в словарь'}).click();await page.getByRole('button',{name:'В словаре'}).waitFor();
  assert.equal(calls.vocab[0].translation,'рука');
  await btn().click();await waitMark('руку');assert.equal(calls.context.length,1);assert.equal(calls.translate.length,1);
  console.log('PASS explicit click, context match, baseline vocabulary, cache');
  await second.click();await btn().waitFor();assert.equal(await target.count(),0);await btn().click();await waitMark('способ');
  assert.equal(calls.context[1].source_start,7);assert.equal(calls.context[1].text,method);
  console.log('PASS repeated surface in another sentence');
  await page.locator('[data-paragraph="0"]').evaluate(el=>{
    const a=el.querySelector('[data-ti="4"]').firstChild,b=el.querySelector('[data-ti="6"]').firstChild;
    const r=document.createRange();r.setStart(a,0);r.setEnd(b,b.textContent.length);
    const sel=getSelection();sel.removeAllRanges();sel.addRange(r);
  });
  await page.locator('.selbar').getByRole('button',{name:'Сопоставить'}).click();
  await waitMark('решить проблему');
  assert.equal(calls.context[2].source_kind,'phrase');assert.equal(calls.context[2].source_end,7);
  assert.equal(calls.translate.length,2);
  assert.equal(await page.locator('article .context-source').allTextContents().then(x=>x.join('')),'問題を解決する');
  assert.equal(await page.locator('.context-gloss').count(),0);
  console.log('PASS real DOM Range phrase, local offsets and reuse');
  await page.locator('.para').first().hover();
  await page.locator('.para').first().getByRole('button',{name:'Перевести абзац'}).click();
  await page.locator('.ru').getByText(handRu+' '+methodRu,{exact:true}).waitFor();
  await second.click();await btn().click();await waitMark('способ');
  assert.equal(calls.context[3].source_start,len(hand)+7);assert.equal(calls.translate.length,3);assert.ok(calls.context[3].alignment);
  console.log('PASS reuse paragraph alignment and absolute offsets');
  if(screenshots) await page.screenshot({path:path.join(screenshots,'reader-desktop.png'),fullPage:true});
  const emoji=page.locator('[data-pi="1"][data-ti="1"]');
  await emoji.click();await btn().waitFor();nextReason='embedding_busy';await btn().click();
  await page.getByText('Модель занята. Повторите чуть позже.').waitFor();
  assert.equal(await target.count(),0);assert.equal(calls.context[4].source_start,1);
  nextReason='small_span_margin';await page.getByRole('button',{name:'Повторить'}).click();
  await page.getByText('Несколько вариантов перевода имеют близкие оценки.').waitFor();
  assert.equal(await target.count(),0);assert.equal(calls.context.length,6);
  console.log('PASS busy retry and ambiguous abstention with emoji');
  // Delay a new occurrence result, then change source before completion.
  await page.locator('[data-pi="2"][data-ti="2"]').click();await btn().waitFor();
  waitNext=true;await btn().click();await page.waitForFunction(()=>document.querySelector('.context-match')?.innerText.includes('Ищу соответствие'));
  for(let i=0;i<100 && !delayResolve;i++)await new Promise(r=>setTimeout(r,10));
  assert.ok(delayResolve);await first.click();delayResolve();
  await btn().waitFor();await page.waitForTimeout(150);assert.equal(await target.count(),0);
  assert.equal(await page.locator('.context-match').count(),0);
  console.log('PASS stale result cannot highlight the next selection');
  await btn().click();await waitMark('руку');
  await page.setViewportSize({width:390,height:844});await page.waitForTimeout(150);
  const width=await page.evaluate(()=>({sw:document.documentElement.scrollWidth,w:innerWidth}));
  assert.ok(width.sw<=width.w,JSON.stringify(width));
  await page.locator('.context-match').scrollIntoViewIfNeeded();
  if(screenshots) await page.screenshot({path:path.join(screenshots,'reader-mobile.png'),fullPage:true});
  console.log('PASS mobile viewport, no horizontal overflow');
  await page.setViewportSize({width:1280,height:850});
  const toggle=page.getByRole('checkbox',{name:'Грамматический разбор'});
  assert.equal(await toggle.isChecked(),true);
  const oldContextCount=calls.context.length,oldTranslateCount=calls.translate.length;
  await toggle.uncheck();await waitMark('руку');
  assert.equal(await page.getByText('Разбор по словам',{exact:true}).count(),0);
  await toggle.check();await page.getByText('Разбор по словам',{exact:true}).waitFor();await waitMark('руку');
  assert.equal(calls.context.length,oldContextCount);assert.equal(calls.translate.length,oldTranslateCount);
  await page.locator('.para').nth(3).hover();
  await page.locator('.para').nth(3).getByRole('button',{name:'Перевести абзац'}).click();
  await page.getByText(rainRu,{exact:true}).waitFor();
  await page.getByText('Распознанные конструкции',{exact:true}).waitFor();
  await page.getByText('Продолжавшееся действие или состояние в прошлом',{exact:true}).waitFor();
  const afterRainCount=calls.translate.length;
  await toggle.uncheck();
  assert.equal(await page.getByText('Разбор по словам',{exact:true}).count(),0);
  assert.equal(await page.getByText('Распознанные конструкции',{exact:true}).count(),0);
  await page.getByText(rainRu,{exact:true}).waitFor();
  await toggle.check();
  await page.getByText('Распознанные конструкции',{exact:true}).waitFor();
  assert.equal(calls.translate.length,afterRainCount);
  assert.equal(await page.getByText('Подробные пояснения недоступны',{exact:false}).count(),0);
  assert.ok(calls.translate.every(b=>b.explain===false));
  console.log('PASS local grammar toggle, patterns, no extra requests or Claude');
  assert.deepEqual(errors,[]);
  console.log('ALL 8 BROWSER SCENARIOS PASS',JSON.stringify({requests:{context:calls.context.length,translate:calls.translate.length,lookup:calls.lookup.length}}));
 } finally {await browser?.close(); await server.close()}
})().catch(e=>{console.error(e);process.exit(1)});
