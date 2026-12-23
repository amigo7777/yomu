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
const handEn = 'He raised his hand.', methodEn = 'There is a way to solve the problem.';
const toks1 = [w('手'),w('を'),w('上げた','上げる'),x('。')];
const toks2 = [w('問題'),w('を'),w('解決する','解決する'),w('手'),w('が'),w('ある'),x('。')];
const para = (idx,tokens) => ({idx,text:tokens.map(t=>t.s).join(''),tokens});
const paras = [para(0,[...toks1,...toks2]),para(1,[x('🐈'),...toks1]),para(2,[w('手'),w('と'),w('手'),w('を'),w('合わせた'),x('。')]),para(3,[w('雨'),w('が'),w('降っていた','降る'),x('。')])];
const len = s => Array.from(s).length;
const sub = (s,a,b) => Array.from(s).slice(a,b).join('');
const baseOut = {source:'madlad',level:'N5',notes:[],tip:'',explained:false,words:[]};
const korean = para(0,[w('손을'),x(' '),w('들었다'),x('.')]);
const english = para(0,[{...w('Dr.'),r:'',ro:''},x(' '),{...w('Smith'),r:'',ro:''},x(' '),{...w('arrived','arrive'),r:'',ro:''},x('. '),{...w('He'),r:'',ro:''},x(' '),{...w('left','leave'),r:'',ro:''},x('.')]);
english.sentences = [{index:0,start:0,end:18,text:'Dr. Smith arrived.'},{index:1,start:19,end:27,text:'He left.'}];
const russian = para(0,[{...w('г'),r:'',ro:''},x('. '),{...w('Москва','москва'),r:'',ro:''},x('. '),{...w('Дети','ребёнок'),r:'',ro:''},x(' '),{...w('читали','читать'),r:'',ro:'',pl:'глагол'},x(' '),{...w('книгу','книга'),r:'',ro:''},x('.')]);
russian.sentences = [{index:0,start:0,end:10,text:'г. Москва.'},{index:1,start:11,end:29,text:'Дети читали книгу.'}];
const koName=para(0,[{...w('라쇼몬'),r:'',ro:'rasyomon',p:'NNP',pl:'имя собственное',n:'proper'}]);
const articlePara=para(0,[{...w('A','a'),r:'',ro:'',p:'DET',pl:'определитель'},x(' '),w('book'),x('. '),{...w('The','the'),r:'',ro:'',p:'DET',pl:'определитель'},x(' '),w('book'),x('.')]);
articlePara.sentences=[{index:0,start:0,end:7,text:'A book.'},{index:1,start:8,end:17,text:'The book.'}];
const idiom=para(0,[w('He','he'),x(' '),w('gave','give'),x(' '),w('up'),x('.')]);
idiom.sentences=[{index:0,start:0,end:11,text:'He gave up.'}];
const idiomWordInfo=idiom.tokens.filter(t=>t.t==='w').map(t=>({surface:t.s,lemma:t.l,reading:'',romanization:'',pos:'слово',level:null,parts:[]}));
const expression = target => ({id:'en-give-up', source_lang:'en', canonical:'give up', surface:'gave up', start:3,end:10,
  kind:'phrasal_verb',gloss_lang:target,gloss:target==='ja'?'諦める・やめる':'сдаться; отказаться',status:'candidate',source:'yomu_expression_lexicon',version:'1'});
const book = {id:1,title:'Проверка контекстного Reader',lang:'ja',visibility:'private',status:'ready',error:null,paragraphs_count:4,is_owner:false,created_at:'2026-12-17'};
const card = {kind:'word',source:'dict',trust:'dictionary',title:'手',lemma:'手',reading:'て',romanization:'te',pos:'существительное',translation:'рука',level:'N5',grammar:null,name:null,entries:[{headword:'手',reading:'て',en:['hand; arm'],ru:['рука'],level:'N5'}],parts:[],kanji:[],notice:null};
function segments(targetLang) {
 const h=targetLang==='en'?handEn:handRu, m=targetLang==='en'?methodEn:methodRu;
 const a=len(hand),b=len(h)+1;
 return {source_lang:'ja',target_lang:targetLang,offset_encoding:'unicode_codepoint',
 source_segments:[{index:0,start:0,end:a,text:hand},{index:1,start:a,end:len(hand+method),text:method}],
 target_segments:[{index:0,start:0,end:b-1,text:h},{index:1,start:b,end:len(h+' '+m),text:m}],
 units:[{source_indices:[0],target_indices:[0],source_start:0,source_end:a,target_start:0,target_end:b-1,alignment_type:'1:1',status:'matched'},
 {source_indices:[1],target_indices:[1],source_start:a,source_end:len(hand+method),target_start:b,target_end:len(h+' '+m),alignment_type:'1:1',status:'matched'}]};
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
 const selected=b.target_lang==='en'
   ? (b.source_kind==='phrase'?'solve the problem':sourceText.includes('問題')?'way':'hand')
   : (b.source_kind==='phrase'?'решить проблему':sourceText.includes('問題')?'способ':'руку');
 const i=targetText.indexOf(selected);
 const spanStart=targetStart+len(targetText.slice(0,i));
 const status=reason ? (reason==='small_span_margin'?'ambiguous':'unresolved'):'suggested';
 return {offset_encoding:'unicode_codepoint',source_kind:b.source_kind,mode:'alignment',status,reason:reason||'span_threshold_and_margin_met',
 context:{source_lang:b.lang,source_text:sourceText,source_start:sourceStart,source_end:sourceEnd,occurrence:{start:b.source_start,end:b.source_end,token:{s:o,t:'w'}},target_status:'available',
 target:{lang:b.target_lang,text:targetText,start:targetStart,end:targetEnd,scope:'single_sentence',provenance:b.alignment?'aligned':'provided_sentence'}},
 lexical:{assessments:b.source_kind==='phrase'?[]:[{candidate:{gloss:sourceText.includes('問題')?'means; way':'hand; arm',gloss_lang:'en',reading_match:'match'}}]},
 word_alignment:{status,reason:reason||'span_threshold_and_margin_met',suggested_span:reason?null:{text:selected,start:spanStart,end:spanStart+len(selected),word_count:selected.split(' ').length},suggested_candidate_index:reason||b.source_kind==='phrase'?null:0,candidate_reason:null,margin:.1}};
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
 const calls={context:[],translate:[],lookup:[],vocab:[],meanings:[],expressions:[]};
 let waitExpression=false,releaseExpression=null;
 let waitLookup=false,releaseLookup=null,badLookup=false;
 let waitSave=false,releaseSave=null;
 let nextVocabId=2;
 const vocabStore=new Map([['ja:山',{id:1,lang:'ja',word:'山',surface:'山',reading:'やま',
   translation:'mountain',context:'山を見る。',book_id:1,created_at:'2026-12-17',translations:[
     {target_lang:'ru',translation_lang:null,kind:'legacy',translation:'mountain',source:null,trust:null,
       surface:'山',reading:'やま',context:'山を見る。',book_id:1,created_at:'2026-12-17'}]}]]);
 let failMeanings=false, waitMeanings=false, releaseMeanings=null;
 let nextReason=null, delayResolve=null, waitNext=false;
 let waitTranslation=false, releaseTranslation=null, badTarget=false;
 await page.addInitScript(()=>localStorage.setItem('token','mock'));
 await page.route('**/api/**',async route=>{
  const req=route.request(), url=new URL(req.url()), path=url.pathname;
  const send=data=>route.fulfill({status:200,contentType:'application/json',body:JSON.stringify(data)});
  if(path==='/api/auth/me')return send({id:1,email:'test@example.com'});
  if(path==='/api/books/1')return send(book);
  if(path==='/api/books/1/paragraphs')return send(paras);
  if(path==='/api/books/2')return send({...book,id:2,lang:'ko',title:'Корейская книга',paragraphs_count:1});
  if(path==='/api/books/2/paragraphs')return send([korean]);
  if(path==='/api/books/3')return send({...book,id:3,lang:'en',title:'Английская книга',paragraphs_count:1});
  if(path==='/api/books/3/paragraphs')return send([english]);
  if(path==='/api/books/4')return send({...book,id:4,lang:'ru',title:'Русская книга',paragraphs_count:1});
  if(path==='/api/books/4/paragraphs')return send([russian]);
  if(path==='/api/books/5')return send({...book,id:5,lang:'ko',title:'Корейское название',paragraphs_count:1});
  if(path==='/api/books/5/paragraphs')return send([koName]);
  if(path==='/api/books/6')return send({...book,id:6,lang:'en',title:'Артикли',paragraphs_count:1});
  if(path==='/api/books/6/paragraphs')return send([articlePara]);
  if(path==='/api/books/7')return send({...book,id:7,lang:'en',title:'Устойчивые выражения: тест',paragraphs_count:1});
  if(path==='/api/books/7/paragraphs')return send([idiom]);
  if(path==='/api/vocab/keys')return send([...vocabStore.values()].filter(v=>v.lang===url.searchParams.get('lang'))
    .flatMap(v=>v.translations.map(x=>({word:v.word,target_lang:x.target_lang}))));
  if(path==='/api/vocab'&&req.method()==='GET')return send([...vocabStore.values()]);

  if(path==='/api/lookup') {
    const b=req.postDataJSON();calls.lookup.push(b);
    const base={...card,source_lang:b.lang,target_lang:b.target_lang,translation_lang:b.target_lang,
      title:b.token.s,lemma:b.token.l,supplemental_glosses:[]};
    if(waitLookup){waitLookup=false;await new Promise(r=>releaseLookup=r)}
    if(badLookup){badLookup=false; return send({...base,target_lang:'ko'})}
    if(b.lang==='ko'&&b.token.n)return send({...base,kind:'name',source:'rules',trust:'curated',reading:null,romanization:'rasyomon',pos:'имя собственное',translation:'Расёмон',translation_lang:'ru',level:null,entries:[],name:{kinds:['Имя собственное'],translit:'Расёмон',alternatives:[],guessed:false},notice:'Устоявшееся русское написание.'});
    if(b.lang==='en'&&b.token.p==='DET')return send({...base,kind:'grammar',source:'rules',trust:'curated',reading:null,romanization:null,pos:'определитель',translation:null,translation_lang:null,level:null,entries:[],grammar:{title:b.token.l==='the'?'the — определённый артикль':'a — неопределённый артикль',explanation:'Обычно отдельно не переводится.',examples:[],level:null,kind:'article'}});
    if(b.lang==='en')return send({...base,source:'mt:madlad',trust:'auto',reading:null,romanization:null,pos:'имя собственное',translation:b.target_lang==='ja'?'スミス':'Смит',level:null,entries:[],notice:'Автоперевод одиночного слова может быть неточным.'});
    if(b.lang==='ru')return send({...base,source:'mt:madlad',trust:'auto',reading:null,romanization:null,pos:'глагол',translation:{en:'read',ja:'読む',ko:'읽다'}[b.target_lang],level:null,entries:[],parts:[{form:b.token.s,label:'глагол, прошедшее время',kb:null}],notice:'Морфологический разбор по словарю.'});
    return send({...base,translation:b.target_lang==='en'?'hand; arm':'рука',
      supplemental_glosses:[{lang:b.target_lang==='en'?'ru':'en',values:[b.target_lang==='en'?'рука':'hand; arm'],dataset_keys:[]}]})
  }
  if(path==='/api/vocab'&&req.method()==='POST'){
    const b=req.postDataJSON();calls.vocab.push(b);
    if(waitSave){waitSave=false;await new Promise(r=>releaseSave=r)}
    const key=b.lang+':'+b.word;
    const {lang,word,...value}=b;
    const parent=vocabStore.get(key)||{id:nextVocabId++,lang,word,surface:b.surface,reading:b.reading,
      translation:null,context:b.context,book_id:b.book_id,created_at:'2026-12-17',translations:[]};
    parent.translations=parent.translations.filter(x=>x.target_lang!==value.target_lang);
    parent.translations.push({...value,created_at:'2026-12-17'});
    if(value.target_lang===(lang==='ru'?'en':'ru'))parent.translation=value.translation;
    vocabStore.set(key,parent);
    return send(parent);
  }
  if(path.startsWith('/api/vocab/')&&req.method()==='DELETE'){
    const [, , , id, , target]=path.split('/');
    const match=[...vocabStore.entries()].find(([,v])=>v.id===Number(id));
    if(match){const [key,value]=match;
      if(target){value.translations=value.translations.filter(v=>v.target_lang!==target);
        if(!value.translations.length)vocabStore.delete(key)}
      else vocabStore.delete(key);
    }
    return route.fulfill({status:204});
  }
  if(path==='/api/lookup/expressions'){
    const b=req.postDataJSON();calls.expressions.push(b);
    if(b.text===idiom.text&&waitExpression){waitExpression=false;await new Promise(r=>releaseExpression=r)}
    return send({source_lang:b.lang,target_lang:b.target_lang,source_start:b.source_start,source_end:b.source_end,
      offset_encoding:'unicode_codepoint',expressions:b.text===idiom.text&&b.source_start===3?[expression(b.target_lang)]:[]});
  }
  if(path==='/api/translate'){
    const b=req.postDataJSON();calls.translate.push(b);
    assert.ok((b.lang==='ru'?['en','ja','ko']:b.lang==='en'?['ru','ja']:['ru','en']).includes(b.target_lang));
    const en=b.target_lang==='en', h=en?handEn:handRu, m=en?methodEn:methodRu;
    const out={...baseOut,source_lang:b.lang,target_lang:badTarget?(en?'ru':'en'):b.target_lang};
    badTarget=false;
    if(waitTranslation){waitTranslation=false;await new Promise(r=>releaseTranslation=r)}
    if(b.text===idiom.text)return send({...out,translation:b.target_lang==='ja'?'彼は諦めた。':'Он сдался.',words:idiomWordInfo,level:null,alignment:null});
    if(b.lang==='en')return send({...out,translation:b.target_lang==='ja'?'スミス博士が到着した。':'Доктор Смит прибыл.',level:null,alignment:null,
      grammar_patterns:[{id:'en_past_simple',pattern:'Past Simple',surface:'arrived',start:10,end:17,meaning:'Форма прошедшего времени. Простая форма.',status:'candidate'}]});
    if(b.lang==='ru')return send({...out,translation:{en:'The children were reading a book.',ja:'子供たちは本を読んでいた。',ko:'아이들은 책을 읽고 있었다.'}[b.target_lang],level:null,alignment:null,
      words:[{surface:'читали',lemma:'читать',reading:'',romanization:'',pos:'глагол',parts:[{form:'читали',label:'глагол, прошедшее время'}],level:null}],
      grammar_patterns:[{id:'ru_subject_verb_agreement',pattern:'Согласование подлежащего и сказуемого',surface:'Дети читали',start:0,end:11,meaning:'Возможное согласование подлежащего со сказуемым: множественное число.',status:'candidate'}]});
    if(b.text===korean.text)return send({...out,translation:h,alignment:null});
    if(b.text==='問題を解決する')return send({...out,translation:en?'Solve the problem.':'Решить проблему.',alignment:null});
    if(b.text===rain)return send({...out,translation:en?'It was raining.':rainRu,
      words:[{surface:'降っていた',lemma:'降る',reading:'ふっていた',romanization:'futteita',pos:'глагол',parts:[],level:'N5'}],
      grammar_patterns:[{id:'aspect_past',pattern:'ていた',surface:'ていた',start:4,end:7,meaning:'Продолжавшееся действие или состояние в прошлом',status:'candidate'}]});
    if(b.text===hand+method)return send({...out,translation:h+' '+m,alignment:segments(b.target_lang)});
    const t=b.text.includes('問題')?m:b.text.includes('合わせた')?(en?'He clasped his hands.':'Он сложил руки.'):b.text.startsWith('🐈')?'🐈 '+h:h;
    return send({...out,translation:t,alignment:null});
  }
  if(path==='/api/lookup/meanings'){
    const b=req.postDataJSON();calls.meanings.push(b);
    if(waitMeanings){waitMeanings=false;await new Promise(r=>releaseMeanings=r)}
    if(failMeanings&&b.target_lang==='en')return route.fulfill({status:503,body:'optional unavailable'})
    if(b.text===idiom.text)return send({source_lang:b.lang,target_lang:b.target_lang,total:3,offset:0,next_offset:null,
      words:idiomWordInfo.map((w,index)=>({surface:w.surface,lemma:w.lemma,index,text:null,lang:null,kind:'unavailable',source:null})),
      expressions:[expression(b.target_lang)]});
    const word=b.lang==='ru'?{surface:'читали',lemma:'читать',text:{en:'were reading',ja:'読んでいた',ko:'읽고 있었다'}[b.target_lang]}:
      {surface:'降っていた',lemma:'降る',text:b.target_lang==='en'?'was raining':'шёл'};
    return send({source_lang:b.lang,target_lang:b.target_lang,total:1,offset:0,next_offset:null,words:[{...word,index:0,lang:b.target_lang,kind:'auto',source:'madlad'}]});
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
  const language=page.getByLabel('Язык перевода');
  assert.equal(await language.inputValue(),'ru');
  const translationCard=page.locator('section.card').filter({has:page.getByRole('button',{name:'Закрыть перевод'})});
  const assertCard=async(label,source)=>{
    await translationCard.waitFor();
    assert.equal(await translationCard.locator('.card-head b').innerText(),label);
    assert.equal(await translationCard.locator('.orig').innerText(),source);
  };
  // No open translation: changing the preference is idle.
  await language.selectOption('en');await language.selectOption('ru');
  assert.equal(await translationCard.count(),0);assert.equal(calls.translate.length,0);assert.equal(calls.context.length,0);
  const waitMark=async(text)=>{await target.waitFor();assert.equal(await target.textContent(),text)};
  const selectWord=async(el)=>{await el.click();await btn().waitFor();await page.getByRole('button',{name:'Сохранить в словарь'}).waitFor()};
  await selectWord(first);assert.equal(calls.context.length,0);assert.equal(calls.translate.length,0);
  const supplemental=page.locator('.meaning details.supplemental-glosses');
  const supplementalLabel=supplemental.locator('summary');
  await supplementalLabel.waitFor();
  assert.equal(await supplementalLabel.innerText(),'Значения на других языках');
  const englishGloss=supplemental.locator('span[lang=en]');
  assert.equal(await englishGloss.isVisible(),false);
  const beforeDisclosure={lookup:calls.lookup.length,translate:calls.translate.length,context:calls.context.length};
  await supplementalLabel.click();
  await englishGloss.waitFor({state:'visible'});
  assert.equal(await englishGloss.innerText(),'hand; arm');
  await supplementalLabel.click();
  await englishGloss.waitFor({state:'hidden'});
  assert.deepEqual({lookup:calls.lookup.length,translate:calls.translate.length,context:calls.context.length},beforeDisclosure);
  // Expanding again must not persist to a new selected occurrence.
  await supplementalLabel.click();
  await englishGloss.waitFor({state:'visible'});
  console.log('PASS supplemental dictionary glosses collapsed by default, expandable locally without API calls');
  await btn().click();await waitMark('руку');
  assert.equal(calls.translate[0].explain,false);assert.equal(calls.translate[0].target_lang,'ru');assert.equal(calls.context[0].target_lang,'ru');assert.equal(calls.context[0].source_start,0);assert.equal(calls.context[0].source_end,1);
  assert.equal(await page.locator('.context-gloss').innerText(),'Предложенное словарное значение · EN\nhand; arm');
  await page.getByRole('button',{name:'Сохранить в словарь'}).click();await page.getByRole('button',{name:'В словаре'}).waitFor();
  assert.equal(calls.vocab[0].translation,'рука');
  assert.equal(calls.vocab[0].target_lang,'ru');
  assert.equal(calls.vocab[0].translation_lang,'ru');
  await btn().click();await waitMark('руку');assert.equal(calls.context.length,1);assert.equal(calls.translate.length,1);
  console.log('PASS explicit click, context match, baseline vocabulary, cache');
  await second.click();await btn().waitFor();assert.equal(await target.count(),0);
  await supplementalLabel.waitFor();
  assert.equal(await englishGloss.isVisible(),false);
  await btn().click();await waitMark('способ');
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
  // Switching languages keeps the open sentence card and starts exactly one
  // new translation, but does not automatically call contextual inference.
  await first.click();await btn().click();await waitMark('руку');
  await supplementalLabel.waitFor();
  await supplementalLabel.click();
  await englishGloss.waitFor({state:'visible'});
  const beforeSwitch={t:calls.translate.length,c:calls.context.length,l:calls.lookup.length};
  const openCard=await translationCard.elementHandle();
  waitTranslation=true;releaseTranslation=null;
  await language.selectOption('en');
  await translationCard.getByText('Перевожу…',{exact:true}).waitFor();
  await assertCard('Предложение',hand);
  assert.ok(await openCard.evaluate(el=>el.isConnected));
  assert.equal(await page.locator('p.ru').count(),0);
  assert.equal(await page.locator('.context-match').count(),0);
  assert.equal(await page.locator('article .context-source').count(),0);
  for(let i=0;i<100&&!releaseTranslation;i++)await new Promise(r=>setTimeout(r,10));
  assert.ok(releaseTranslation);releaseTranslation();
  await page.getByText(handEn,{exact:true}).waitFor();
  await assertCard('Предложение',hand);
  assert.ok(await openCard.evaluate(el=>el.isConnected));
  assert.equal(calls.translate.length,beforeSwitch.t+1);assert.equal(calls.context.length,beforeSwitch.c);
  await page.locator('.meaning .ru[lang="en"]').getByText('hand; arm',{exact:true}).waitFor();
  assert.equal(calls.lookup.length,beforeSwitch.l+1);
  assert.equal(calls.lookup.at(-1).target_lang,'en');
  assert.deepEqual(calls.translate.at(-1),{lang:'ja',text:hand,explain:false,target_lang:'en'});
  await btn().click();await waitMark('hand');
  assert.equal(await page.locator('p.ru').getAttribute('lang'),'en');
  assert.equal(await page.locator('.context-match-value').getAttribute('lang'),'en');
  assert.equal(calls.translate.at(-1).target_lang,'en');assert.equal(calls.context.at(-1).target_lang,'en');
  assert.equal(calls.translate.length,beforeSwitch.t+1);assert.equal(calls.context.length,beforeSwitch.c+1);
  assert.equal(await page.locator('.context-match-value').innerText(),'hand');
  await supplementalLabel.waitFor();
  const russianGloss=supplemental.locator('span[lang=ru]');
  assert.equal(await russianGloss.isVisible(),false);
  await supplementalLabel.click();
  await russianGloss.waitFor({state:'visible'});
  assert.equal(await russianGloss.innerText(),'рука');
  await supplementalLabel.click();
  await russianGloss.waitFor({state:'hidden'});
  await page.getByRole('button',{name:'Сохранить в словарь'}).click();
  await page.getByRole('button',{name:'В словаре'}).waitFor();
  assert.equal(calls.vocab.at(-1).target_lang,'en');
  assert.equal(calls.vocab.at(-1).translation,'hand; arm');
  assert.equal(vocabStore.get('ja:手').translations.length,2);
  assert.equal(vocabStore.get('ja:手').translations.find(v=>v.target_lang==='ru').translation,'рука');
  console.log('PASS language switch, English word card and contextual result, Russian gloss labelled separately; both values saved');

  await page.locator('.para').first().hover();
  await page.locator('.para').first().getByRole('button',{name:'Перевести абзац'}).click();
  await page.getByText(handEn+' '+methodEn,{exact:true}).waitFor();
  const enParagraphCount=calls.translate.length;
  await second.click();await btn().click();await waitMark('way');
  assert.equal(calls.translate.length,enParagraphCount);
  assert.equal(calls.context.at(-1).alignment.target_lang,'en');
  assert.equal(calls.context.at(-1).source_start,len(hand)+7);
  await page.locator('[data-paragraph="0"]').evaluate(el=>{
    const a=el.querySelector('[data-ti="4"]').firstChild,b=el.querySelector('[data-ti="6"]').firstChild;
    const r=document.createRange();r.setStart(a,0);r.setEnd(b,b.textContent.length);
    const sel=getSelection();sel.removeAllRanges();sel.addRange(r);
  });
  await page.locator('.selbar').getByRole('button',{name:'Сопоставить'}).click();
  await waitMark('solve the problem');
  assert.equal(calls.context.at(-1).target_lang,'en');
  assert.equal(calls.context.at(-1).source_kind,'phrase');
  assert.equal(calls.translate.length,enParagraphCount);
  console.log('PASS English paragraph alignment and phrase offsets');

  // Preserve the actual open paragraph, not the last selected word or phrase.
  const beforeParagraphSwitch={t:calls.translate.length,c:calls.context.length};
  await language.selectOption('ru');
  await page.getByText(handRu+' '+methodRu,{exact:true}).waitFor();
  await assertCard('Абзац',hand+method);
  assert.equal(calls.translate.length,beforeParagraphSwitch.t+1);
  assert.equal(calls.translate.at(-1).text,hand+method);
  assert.equal(calls.translate.at(-1).target_lang,'ru');
  assert.equal(calls.context.length,beforeParagraphSwitch.c);
  assert.equal(await page.locator('.context-match').count(),0);
  await language.selectOption('en');
  await page.getByText(handEn+' '+methodEn,{exact:true}).waitFor();
  await assertCard('Абзац',hand+method);
  assert.equal(calls.translate.length,beforeParagraphSwitch.t+2);
  assert.equal(calls.context.length,beforeParagraphSwitch.c);
  console.log('PASS paragraph automatically retranslated in both directions');

  // Change language while a contextual request waits for its translation.
  await page.getByRole('button',{name:'Закрыть перевод'}).click();
  await language.selectOption('ru');
  await first.click();await btn().waitFor();
  waitTranslation=true;releaseTranslation=null;
  const beforeDelayed=calls.context.length;
  await btn().click();
  await page.waitForFunction(()=>document.querySelector('.context-match')?.innerText.includes('Перевожу предложение'));
  for(let i=0;i<100&&!releaseTranslation;i++)await new Promise(r=>setTimeout(r,10));
  assert.ok(releaseTranslation);await language.selectOption('en');
  // The automatic replacement may complete before the old request.
  await page.getByText(handEn,{exact:true}).waitFor();
  await assertCard('Предложение',hand);
  releaseTranslation();
  await btn().waitFor();await page.waitForFunction(()=>!Array.from(document.querySelectorAll('button')).some(b=>b.textContent.includes('Сопоставляю')));
  assert.equal(calls.context.length,beforeDelayed);
  assert.equal(await page.locator('p.ru').innerText(),handEn);
  assert.equal(await page.locator('.context-match').count(),0);
  console.log('PASS delayed translation cannot launch stale context or overwrite new language');

  // An old alignment response cannot update the new language either; use
  // an uncached occurrence so the server really receives the request.
  await page.locator('[data-pi="1"][data-ti="1"]').click();await btn().waitFor();
  waitNext=true;delayResolve=null;
  await btn().click();
  await page.waitForFunction(()=>document.querySelector('.context-match')?.innerText.includes('Ищу соответствие'));
  for(let i=0;i<100&&!delayResolve;i++)await new Promise(r=>setTimeout(r,10));
  assert.ok(delayResolve);await language.selectOption('ru');
  await page.getByText('🐈 '+handRu,{exact:true}).waitFor();delayResolve();
  await assertCard('Предложение','🐈'+hand);
  await btn().waitFor();await page.waitForFunction(()=>!Array.from(document.querySelectorAll('button')).some(b=>b.textContent.includes('Сопоставляю')));
  assert.equal(await page.locator('.context-match').count(),0);assert.equal(await target.count(),0);
  badTarget=true;
  const beforeBad=calls.context.length;
  await language.selectOption('en');
  await page.getByText('Сервер вернул перевод без нужной языковой пары.',{exact:false}).waitFor();
  await assertCard('Предложение','🐈'+hand);
  assert.equal(await page.locator('p.ru').count(),0);assert.equal(calls.context.length,beforeBad);
  await language.selectOption('ru');
  await page.getByText('🐈 '+handRu,{exact:true}).waitFor();
  assert.equal(await page.locator('p.ru').getAttribute('lang'),'ru');
  console.log('PASS stale context rejected, wrong language response rejected, Russian restored');
  await language.selectOption('en');
  await page.locator('[data-paragraph="0"]').evaluate(el=>{
    const a=el.querySelector('[data-ti="4"]').firstChild,b=el.querySelector('[data-ti="6"]').firstChild;
    const r=document.createRange();r.setStart(a,0);r.setEnd(b,b.textContent.length);
    const sel=getSelection();sel.removeAllRanges();sel.addRange(r);
  });
  const beforeSelection=calls.context.length;
  await page.locator('.selbar').getByRole('button',{name:'Перевести',exact:true}).click();
  await page.getByText('Solve the problem.',{exact:true}).waitFor();
  assert.equal(calls.translate.at(-1).target_lang,'en');
  assert.equal(calls.translate.at(-1).text,'問題を解決する');assert.equal(calls.context.length,beforeSelection);
  assert.equal(await page.locator('p.ru').getAttribute('lang'),'en');
  // Retranslate the stored selected text even when the DOM selection is gone.
  await page.evaluate(()=>getSelection()?.removeAllRanges());
  await language.selectOption('ru');
  await page.getByText('Решить проблему.',{exact:true}).waitFor();
  await assertCard('Выделенное','問題を解決する');
  assert.equal(calls.translate.at(-1).text,'問題を解決する');
  assert.equal(calls.context.length,beforeSelection);
  console.log('PASS selected text automatically retranslated without DOM selection');

  // A rapid round trip must keep only the latest language, when the request
  // for the previous language is still pending.
  waitTranslation=true;releaseTranslation=null;
  await language.selectOption('en');
  await translationCard.getByText('Перевожу…',{exact:true}).waitFor();
  for(let i=0;i<100&&!releaseTranslation;i++)await new Promise(r=>setTimeout(r,10));
  assert.ok(releaseTranslation);
  const pendingResponse=page.waitForResponse(r=>r.url().endsWith('/api/translate')&&r.request().postDataJSON().target_lang==='en');
  await language.selectOption('ru');
  await page.getByText('Решить проблему.',{exact:true}).waitFor();
  releaseTranslation();await pendingResponse;await page.waitForTimeout(100);
  await assertCard('Выделенное','問題を解決する');
  assert.equal(await page.locator('p.ru').innerText(),'Решить проблему.');
  assert.equal(await page.locator('p.ru').getAttribute('lang'),'ru');
  assert.equal(calls.context.length,beforeSelection);
  console.log('PASS rapid language changes ignore late translation');

  // A pending replacement cannot reopen a manually closed card.
  waitTranslation=true;releaseTranslation=null;
  await language.selectOption('en');
  await translationCard.getByText('Перевожу…',{exact:true}).waitFor();
  for(let i=0;i<100&&!releaseTranslation;i++)await new Promise(r=>setTimeout(r,10));
  assert.ok(releaseTranslation);
  const closedResponse=page.waitForResponse(r=>r.url().endsWith('/api/translate')&&r.request().postDataJSON().target_lang==='en');
  await page.getByRole('button',{name:'Закрыть перевод'}).click();
  releaseTranslation();await closedResponse;await page.waitForTimeout(100);
  assert.equal(await translationCard.count(),0);
  const afterClose=calls.translate.length;
  await language.selectOption('ru');
  assert.equal(await translationCard.count(),0);assert.equal(calls.translate.length,afterClose);
  console.log('PASS closing a pending replacement keeps card closed');

  await page.goto(new URL('/books/2',url).href);
  await page.getByRole('heading',{name:'Корейская книга'}).waitFor();
  assert.equal(await language.inputValue(),'ru');
  await language.selectOption('en');
  await page.locator('[data-pi="0"][data-ti="0"]').click();
  await btn().waitFor();await btn().click();await waitMark('hand');
  assert.equal(calls.translate.at(-1).lang,'ko');assert.equal(calls.translate.at(-1).target_lang,'en');
  assert.equal(calls.context.at(-1).lang,'ko');assert.equal(calls.context.at(-1).target_lang,'en');
  assert.equal(calls.context.at(-1).alignment,null);
  await page.setViewportSize({width:390,height:844});await page.waitForTimeout(100);
  assert.ok(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth));
  console.log('PASS Korean-to-English context without sentence alignment and mobile layout');
  await page.setViewportSize({width:1280,height:850});
  await page.goto(new URL('/books/3',url).href);
  await page.getByRole('heading',{name:'Английская книга'}).waitFor();
  assert.deepEqual(await language.locator('option').evaluateAll(nodes=>nodes.map(n=>n.value)),['ru','ja']);
  await page.locator('[data-pi="0"][data-ti="2"]').click();
  await btn().waitFor();
  await page.getByRole('button',{name:'Предложение',exact:true}).click();
  await page.getByText('Доктор Смит прибыл.',{exact:true}).waitFor();
  await assertCard('Предложение','Dr. Smith arrived.');
  assert.equal(calls.lookup.at(-1).context,'Dr. Smith arrived.');
  assert.equal(calls.translate.at(-1).lang,'en');
  await page.getByText('Смит',{exact:true}).waitFor();
  await page.getByRole('button',{name:'Сохранить в словарь'}).click();
  await page.getByRole('button',{name:'В словаре'}).waitFor();
  assert.equal(calls.vocab.at(-1).lang,'en');
  assert.equal(calls.vocab.at(-1).word,'Smith');
  assert.equal(calls.vocab.at(-1).reading,null);
  const beforeJapaneseContext=calls.context.length;
  await language.selectOption('ja');
  await page.getByText('スミス博士が到着した。',{exact:true}).waitFor();
  await assertCard('Предложение','Dr. Smith arrived.');
  assert.equal(calls.translate.at(-1).target_lang,'ja');
  assert.equal(await btn().count(),0);
  assert.equal(calls.context.length,beforeJapaneseContext);
  await language.selectOption('ru');
  await page.getByText('Доктор Смит прибыл.',{exact:true}).waitFor();
  await btn().waitFor();
  console.log('PASS English source, exact abbreviation sentence and RU/JA switching');
  // The new English label must be visible separately from the exact surface,
  // and toggling grammar never creates a translation request.
  await toggle.check();
  await translationCard.getByText('Past Simple',{exact:true}).waitFor();
  await translationCard.getByText('arrived',{exact:true}).waitFor();
  const grammarRequestCount=calls.translate.length;
  await toggle.uncheck();
  assert.equal(await translationCard.getByText('Past Simple',{exact:true}).count(),0);
  await toggle.check();
  await translationCard.getByText('Past Simple',{exact:true}).waitFor();
  assert.equal(calls.translate.length,grammarRequestCount);
  console.log('PASS English grammar name and toggle without extra translation requests');
  await page.goto(new URL('/books/4',url).href);
  await page.getByRole('heading',{name:'Русская книга'}).waitFor();
  assert.deepEqual(await language.locator('option').evaluateAll(nodes=>nodes.map(n=>n.value)),['en','ja','ko']);
  assert.equal(await language.inputValue(),'en');
  await page.locator('[data-pi="0"][data-ti="6"]').click();
  await btn().waitFor();
  await page.getByRole('button',{name:'Предложение',exact:true}).click();
  await page.getByText('The children were reading a book.',{exact:true}).waitFor();
  await assertCard('Предложение','Дети читали книгу.');
  assert.equal(calls.lookup.at(-1).context,'Дети читали книгу.');
  await page.getByText('Автоперевод · Английский',{exact:true}).waitFor();
  const contextCount=calls.context.length;
  for(const [code,txt] of [['ja','子供たちは本を読んでいた。'],['ko','아이들은 책을 읽고 있었다.'],['en','The children were reading a book.']]){
    await language.selectOption(code);
    await page.getByText(txt,{exact:true}).waitFor();
    await assertCard('Предложение','Дети читали книгу.');
    assert.equal(calls.translate.at(-1).target_lang,code);
    await page.locator('.meaning .ru[lang='+code+']').getByText({en:'read',ja:'読む',ko:'읽다'}[code],{exact:true}).waitFor();
    if(code==='ja'){
      await page.getByRole('button',{name:'Сохранить в словарь'}).click();
      await page.getByRole('button',{name:'В словаре'}).waitFor();
      assert.equal(calls.vocab.at(-1).target_lang,'ja');
    }else if(code==='ko')assert.equal(await page.getByRole('button',{name:'Сохранить в словарь'}).isEnabled(),true);
    if(code==='en')await btn().waitFor();else assert.equal(await btn().count(),0);
  }
  assert.equal(calls.context.length,contextCount);
  await page.getByRole('button',{name:'Сохранить в словарь'}).click();
  await page.getByRole('button',{name:'В словаре'}).waitFor();
  assert.equal(calls.vocab.at(-1).lang,'ru');
  assert.equal(calls.vocab.at(-1).word,'читать');
  assert.equal(calls.vocab.at(-1).translation,'read');
  console.log('PASS Russian source, language-aware word card, EN/JA/KO switching');
  await toggle.check();
  const ruPattern = translationCard.getByText('Согласование подлежащего и сказуемого',{exact:true});
  await ruPattern.waitFor();
  assert.equal(await ruPattern.getAttribute('lang'),'ru');
  await translationCard.getByText('Дети читали',{exact:true}).waitFor();
  await translationCard.getByText('Возможное согласование подлежащего со сказуемым: множественное число.',{exact:true}).waitFor();
  const russianGrammarRequests=calls.translate.length;
  await toggle.uncheck();
  assert.equal(await ruPattern.count(),0);
  await toggle.check();
  await ruPattern.waitFor();
  assert.equal(calls.translate.length,russianGrammarRequests);
  await language.selectOption('ja');
  await translationCard.getByText('子供たちは本を読んでいた。',{exact:true}).waitFor();
  await ruPattern.waitFor();
  await language.selectOption('en');
  await translationCard.getByText('The children were reading a book.',{exact:true}).waitFor();
  await ruPattern.waitFor();
  console.log('PASS Russian grammar label, exact surface, toggle and target switch');
  await page.goto(new URL('/books/5',url).href);
  await page.getByRole('heading',{name:'Корейское название'}).waitFor();
  await page.locator('[data-pi="0"][data-ti="0"]').click();
  await page.getByText('Расёмон',{exact:true}).waitFor();
  assert.equal(await page.getByText(/^имя собственное$/i).count(),1);
  await language.selectOption('en');
  await page.getByText('Расёмон',{exact:true}).waitFor();
  await page.getByRole('button',{name:'Сохранить в словарь'}).click();
  await page.getByRole('button',{name:'В словаре'}).waitFor();
  assert.equal(calls.vocab.at(-1).target_lang,'en');
  assert.equal(calls.vocab.at(-1).translation_lang,'ru');
  assert.equal(calls.vocab.at(-1).kind,'name');
  console.log('PASS Korean name rendering without duplicate label, saved as Cyrillic reading');
  await page.goto(new URL('/books/6',url).href);
  await page.getByRole('heading',{name:'Артикли'}).waitFor();
  for(const [ti,title] of [[0,'a — неопределённый артикль'],[4,'the — определённый артикль']]){
    await page.locator('[data-pi="0"][data-ti="'+ti+'"]').click();
    await page.getByText(title,{exact:true}).waitFor();
    assert.equal(await page.getByRole('button',{name:'Сохранить в словарь'}).count(),0);
  }
  console.log('PASS English articles show grammar rather than automatic translation');
  await page.goto(new URL('/books/4',url).href);
  await page.getByRole('heading',{name:'Русская книга'}).waitFor();
  await page.locator('[data-pi="0"][data-ti="6"]').click();
  await btn().waitFor();
  await toggle.uncheck();
  const meaningsBefore=calls.meanings.length;
  await page.getByRole('button',{name:'Предложение',exact:true}).click();
  await translationCard.getByText('The children were reading a book.',{exact:true}).waitFor();
  assert.equal(calls.meanings.length,meaningsBefore);
  await toggle.check();
  await translationCard.getByText('were reading',{exact:true}).waitFor();
  assert.equal(calls.meanings.at(-1).target_lang,'en');
  waitMeanings=true;
  await language.selectOption('ja');
  await translationCard.getByText('子供たちは本を読んでいた。',{exact:true}).waitFor();
  for(let i=0;i<100&&!releaseMeanings;i++) await new Promise(r=>setTimeout(r,10));
  assert.ok(releaseMeanings);
  await language.selectOption('ko');
  await translationCard.getByText('읽고 있었다',{exact:true}).waitFor();
  releaseMeanings();
  await new Promise(r=>setTimeout(r,100));
  assert.equal(await translationCard.getByText('読んでいた',{exact:true}).count(),0);
  assert.equal(await translationCard.getByText('were reading',{exact:true}).count(),0);
  console.log('PASS meaning requests only when grammar shown, target language change rejects delayed old gloss');
  failMeanings=true;
  await language.selectOption('en');
  await translationCard.getByText('The children were reading a book.',{exact:true}).waitFor();
  await translationCard.getByText('Значения слов недоступны. Морфологический разбор сохранён.',{exact:true}).waitFor();
  failMeanings=false;
  await translationCard.getByRole('button',{name:'Повторить загрузку значений'}).click();
  await translationCard.getByText('were reading',{exact:true}).waitFor();
  console.log('PASS independent gloss failure and retry without translation loss');
  await page.goto(new URL('/books/7',url).href);
  await page.getByRole('heading',{name:'Устойчивые выражения: тест'}).waitFor();
  waitExpression=true;
  await page.locator('[data-pi="0"][data-ti="2"]').click();
  for(let i=0;i<100&&!releaseExpression;i++) await new Promise(r=>setTimeout(r,10));
  assert.ok(releaseExpression);
  await language.selectOption('ja');
  await page.getByText('諦める・やめる',{exact:true}).waitFor();
  releaseExpression();
  await new Promise(r=>setTimeout(r,100));
  assert.equal(await page.getByText('сдаться; отказаться',{exact:true}).count(),0);
  assert.equal(calls.expressions.at(-1).source_start,3);
  assert.equal(calls.expressions.at(-1).source_end,7);
  await toggle.check();
  await page.getByRole('button',{name:'Предложение',exact:true}).click();
  await translationCard.getByText('彼は諦めた。',{exact:true}).waitFor();
  await translationCard.getByText('諦める・やめる',{exact:true}).waitFor();
  assert.equal(await translationCard.getByText('Фразовый глагол',{exact:true}).count(),1);
  assert.equal(await translationCard.getByText('Разбор по словам',{exact:true}).count(),1);
  console.log('PASS expression card and paragraph, delayed response ignored on target switch');
  // Word card remains selected and late RU/JA lookups cannot overwrite a
  // newer target. A response with a mismatched declared language is rejected.
  await page.goto(new URL('/books/4',url).href);
  await page.getByRole('heading',{name:'Русская книга'}).waitFor();
  await page.locator('[data-pi="0"][data-ti="6"]').click();
  await page.locator('.meaning .ru[lang=en]').getByText('read',{exact:true}).waitFor();
  assert.equal(await supplemental.count(),0);
  waitLookup=true; releaseLookup=null;
  await language.selectOption('ja');
  for(let i=0;i<100&&!releaseLookup;i++)await new Promise(r=>setTimeout(r,10));
  assert.ok(releaseLookup);
  assert.equal(await page.locator('.meaning .ru').count(),0);
  await language.selectOption('ko');
  await page.locator('.meaning .ru[lang=ko]').getByText('읽다',{exact:true}).waitFor();
  releaseLookup();await page.waitForTimeout(100);
  assert.equal(await page.locator('.meaning .ru').innerText(),'읽다');
  assert.equal(await page.getByRole('button',{name:'Сохранить в словарь'}).isEnabled(),true);
  waitSave=true;releaseSave=null;
  await page.getByRole('button',{name:'Сохранить в словарь'}).click();
  await page.getByRole('button',{name:'Сохраняю…'}).waitFor();
  for(let i=0;i<100&&!releaseSave;i++)await new Promise(r=>setTimeout(r,10));
  assert.ok(releaseSave);
  badLookup=true;
  await language.selectOption('ja');
  await page.getByText('Сервер вернул карточку без нужной языковой пары.',{exact:true}).waitFor();
  assert.equal(await page.locator('.meaning .ru').count(),0);
  await language.selectOption('en');
  await page.locator('.meaning .ru[lang=en]').getByText('read',{exact:true}).waitFor();
  await page.getByRole('button',{name:'В словаре'}).waitFor();
  releaseSave();
  await page.waitForFunction(()=>!Array.from(document.querySelectorAll('button')).some(b=>b.textContent==='Сохраняю…'));
  // Returning to KO after the late save must show the saved target, not EN/JA.
  await language.selectOption('ko');
  await page.locator('.meaning .ru[lang=ko]').getByText('읽다',{exact:true}).waitFor();
  await page.getByRole('button',{name:'В словаре'}).waitFor();
  assert.equal(vocabStore.get('ru:читать').translations.length,3);
  assert.equal(calls.vocab.at(-1).target_lang,'ko');
  console.log('PASS stale and mismatched word cards rejected; pending save isolated by language');
  await page.goto(new URL('/books/6',url).href);
  await page.getByRole('heading',{name:'Артикли'}).waitFor();
  await page.locator('[data-pi="0"][data-ti="0"]').click();
  await page.getByText('a — неопределённый артикль',{exact:true}).waitFor();
  await language.selectOption('ja');
  await page.getByText('a — неопределённый артикль',{exact:true}).waitFor();
  assert.equal(await page.getByRole('button',{name:'Сохранить в словарь'}).count(),0);
  assert.equal(await page.locator('.meaning .ru').count(),0);
  console.log('PASS grammar unchanged when lexical target changes');
  // The actual vocabulary page groups values, applies both filters, keeps
  // legacy text explicitly unverified, and removes only the chosen value.
  await page.goto(new URL('/vocab',url).href);
  await page.getByRole('heading',{name:'Мой словарь'}).waitFor();
  const handEntry=page.locator('.vocab-entry').filter({has:page.locator('.vocab-word').getByText('手',{exact:true})});
  await handEntry.waitFor();
  assert.equal(await handEntry.locator('.vocab-value').count(),2);
  await page.getByText('Старая запись · язык значения не подтверждён',{exact:true}).waitFor();
  const sourceTabs=page.getByRole('tablist',{name:'Язык оригинала'});
  const targetFilter=page.getByLabel('Язык перевода');
  const targetOptions=()=>targetFilter.locator('option').evaluateAll(options=>options.map(o=>o.value));
  assert.deepEqual(await targetOptions(),['all','ru','en','ja','ko']);
  await targetFilter.selectOption('ko');
  await sourceTabs.getByRole('tab',{name:'Русский',exact:true}).click();
  assert.deepEqual(await targetOptions(),['all','en','ja','ko']);
  assert.equal(await targetFilter.inputValue(),'ko');
  await sourceTabs.getByRole('tab',{name:'Английский'}).click();
  assert.deepEqual(await targetOptions(),['all','ru','ja']);
  assert.equal(await targetFilter.inputValue(),'all');
  await targetFilter.selectOption('ru');
  await sourceTabs.getByRole('tab',{name:'Корейский'}).click();
  assert.deepEqual(await targetOptions(),['all','ru','en']);
  assert.equal(await targetFilter.inputValue(),'ru');
  await sourceTabs.getByRole('tab',{name:'Японский'}).click();
  assert.deepEqual(await targetOptions(),['all','ru','en']);
  assert.equal(await targetFilter.inputValue(),'ru');
  await sourceTabs.getByRole('tab',{name:'Все',exact:true}).click();
  assert.deepEqual(await targetOptions(),['all','ru','en','ja','ko']);
  assert.equal(await targetFilter.inputValue(),'ru');
  console.log('PASS source and target filter labels, supported pairs, compatible selection and automatic reset');
  await page.getByRole('tab',{name:'Японский'}).click();
  await targetFilter.selectOption('en');
  await handEntry.getByText('hand; arm',{exact:true}).waitFor();
  assert.equal(await page.locator('.vocab-entry').count(),1);
  assert.equal(await handEntry.locator('.vocab-value').count(),1);
  assert.equal(await handEntry.locator('.vocab-translation').getAttribute('lang'),'en');
  await page.getByLabel('Поиск по словарю').fill('нет такого слова');
  await page.getByText('По выбранным условиям ничего не найдено.',{exact:true}).waitFor();
  await page.getByLabel('Поиск по словарю').fill('hand');
  await handEntry.waitFor();
  await handEntry.getByRole('button',{name:'Убрать значение · Английский'}).click();
  await page.getByText('По выбранным условиям ничего не найдено.',{exact:true}).waitFor();
  await page.getByLabel('Поиск по словарю').fill('');
  await targetFilter.selectOption('ru');
  await handEntry.getByText('рука',{exact:true}).waitFor();
  assert.equal(await handEntry.locator('.vocab-value').count(),1);
  assert.equal(vocabStore.get('ja:手').translations.length,1);
  await page.setViewportSize({width:390,height:844});
  assert.ok(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth));
  console.log('PASS grouped personal dictionary, target and source filters, search, legacy label, individual removal and mobile layout');
  await page.getByRole('tab',{name:'Русский',exact:true}).click();
  assert.equal(await targetFilter.inputValue(),'all');
  const readEntry=page.locator('.vocab-entry').filter({has:page.locator('.vocab-word').getByText('читать',{exact:true})});
  await readEntry.waitFor();
  assert.equal(await readEntry.locator('.vocab-value').count(),3);
  page.once('dialog',dialog=>dialog.dismiss());
  await readEntry.getByRole('button',{name:'Удалить слово читать'}).click();
  assert.equal(await readEntry.locator('.vocab-value').count(),3);
  page.once('dialog',dialog=>dialog.accept());
  await readEntry.getByRole('button',{name:'Удалить слово читать'}).click();
  await readEntry.waitFor({state:'detached'});
  assert.equal(vocabStore.has('ru:читать'),false);
  assert.equal(vocabStore.has('ja:手'),true);
  console.log('PASS whole-word deletion requires confirmation and leaves other words intact');

  await page.setViewportSize({width:1280,height:850});
  await page.goto(new URL('/books/1',url).href);
  await page.getByRole('heading',{name:'Проверка контекстного Reader'}).waitFor();
  await first.click();
  await page.getByRole('button',{name:'В словаре'}).waitFor();
  await language.selectOption('en');
  await page.locator('.meaning .ru[lang=en]').getByText('hand; arm',{exact:true}).waitFor();
  assert.equal(await page.getByRole('button',{name:'Сохранить в словарь'}).isEnabled(),true);
  console.log('PASS reload restores saved-state per language; removed English value is saveable again');
  assert.deepEqual(errors,[]);
  console.log('ALL 33 BROWSER SCENARIOS PASS',JSON.stringify({requests:{context:calls.context.length,translate:calls.translate.length,lookup:calls.lookup.length,expressions:calls.expressions.length}}));
 } finally {await browser?.close(); await server.close()}
})().catch(e=>{console.error(e);process.exit(1)});
