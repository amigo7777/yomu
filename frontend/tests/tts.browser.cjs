// npm install --no-save --package-lock=false playwright; npx playwright install chromium
// node tests/tts.browser.cjs
const { chromium } = require('playwright');
const assert = require('node:assert/strict');

(async () => {
  const { createServer } = await import('vite');
  const server = await createServer({ server: { host: '127.0.0.1', port: 0 } });
  await server.listen();
  let browser;
  try {
    browser = await chromium.launch({ headless: true,
      ...(process.env.YOMU_BROWSER_EXECUTABLE ? { executablePath: process.env.YOMU_BROWSER_EXECUTABLE } : {}) });
    const page = await browser.newPage({ viewport: { width: 1280, height: 850 } });
    const errors = [];
    page.on('pageerror', e => errors.push(String(e)));
    const sentence = '手を上げた。', word = (s, r, l = s) => ({ s, l, r, ro: 'romaji', t: 'w', p: '名詞', pl: 'слово' });
    const tokens = [word('手','て'), word('を','を'), word('上げた','あげた','上げる'), {s:'。',t:'x'}, word('手','て'), word('が','が'), word('痛い','いたい'), {s:'。',t:'x'}];
    const para = { idx:0, text: tokens.map(t => t.s).join(''), tokens };
    const at = '2030-01-01T10:00:00Z';
    const value = { target_lang:'ru', translation_lang:'ru', kind:'dictionary', translation:'рука',
      source:'dictionary', trust:'dictionary', surface:'手', reading:'て', context:sentence, book_id:1, created_at:at };
    const vocab = [
      { id:1, lang:'ja', word:'手', surface:'手', reading:'て', translation:'рука', context:sentence, book_id:1, created_at:at, translations:[value] },
      { id:2, lang:'ko', word:'책', surface:'책', reading:'chaek', translation:'книга', context:'책을 읽어요.', book_id:null, created_at:at,
        translations:[{...value,surface:'책',reading:'chaek',translation:'книга',context:'책을 읽어요.',book_id:null}] },
    ];
    const study = { item_id:1, lang:'ja', word:'上げる', surface:'上げた', reading:'あげた', target_lang:'ru',
      translation:'поднимать', context:sentence, book_id:1, trust:'dictionary', due_at:at, is_new:true, review_token:'a'.repeat(64) };
    let reviewed = false, releaseReview;
    const calls = [];
    await page.addInitScript(() => {
      localStorage.setItem('token','mock');
      const voice = (voiceURI, name, lang, localService = true, isDefault = true) => ({voiceURI,name,lang,localService,default:isDefault});
      const synth = new EventTarget();
      let active = null;
      const state = window.__tts = {
        voices: [voice('ja-a','JA A','ja-JP'),voice('ja-b','JA B','ja-JP',true,false),
          voice('ja-cloud','JA Cloud','ja-JP',false),voice('ko-cloud','KO Cloud','ko-KR',false),
          voice('en','EN','en-US'),voice('ru','RU','ru-RU')],
        calls:[], cancels:0,
        finish() {const ended=active; active=null; ended?.onend?.();},
        addKorean() {this.voices.push(voice('ko','KO','ko-KR')); synth.dispatchEvent(new Event('voiceschanged'));},
      };
      synth.getVoices = () => state.voices;
      synth.speak = u => { active=u; state.calls.push({text:u.text, voice:u.voice.voiceURI, lang:u.lang, rate:u.rate}); };
      synth.cancel = () => { state.cancels++; const canceled=active; active=null; canceled?.onerror?.({error:'canceled'}); };
      Object.defineProperty(window,'speechSynthesis',{value:synth,configurable:true});
      Object.defineProperty(window,'SpeechSynthesisUtterance',{value:class {constructor(text){this.text=text;}},configurable:true});
    });
    await page.route('**/api/**', async route => {
      const req=route.request(), url=new URL(req.url()), path=url.pathname;
      calls.push(path);
      const send = (data,status=200) => route.fulfill({status,json:data});
      if(path==='/api/auth/me')return send({id:1,email:'test@example.com'});
      if(path==='/api/books/1')return send({id:1,title:'TTS',lang:'ja',visibility:'private',status:'ready',error:null,paragraphs_count:1,is_owner:false,created_at:at});
      if(path==='/api/books/1/paragraphs')return send([para]);
      if(path==='/api/vocab/keys')return send([]);
      if(path==='/api/vocab')return send(vocab);
      if(path==='/api/lookup') {
        const b=req.postDataJSON();
        return send({kind:'word',source:'dict',trust:'dictionary',source_lang:b.lang,target_lang:b.target_lang,translation_lang:b.target_lang,
          title:b.token.s,lemma:b.token.l,reading:b.token.r,romanization:'te',pos:'слово',translation:b.target_lang==='en'?'hand':'рука',
          level:'N5',grammar:null,name:null,entries:[],parts:[],kanji:[],notice:null,supplemental_glosses:[]});
      }
      if(path==='/api/lookup/expressions') {const b=req.postDataJSON();return send({source_lang:b.lang,target_lang:b.target_lang,
        source_start:b.source_start,source_end:b.source_end,offset_encoding:'unicode_codepoint',expressions:[]});}
      if(path==='/api/translate'){const b=req.postDataJSON();return send({source_lang:b.lang,target_lang:b.target_lang,
        translation:b.target_lang==='en'?'He raised his hand.':'Он поднял руку.',source:'madlad',level:'N5',notes:[],tip:'',explained:false,words:[]});}
      if(path==='/api/study/next')return send({total:1,due_count:reviewed?0:1,card:reviewed?null:study,next_due_at:reviewed?at:null});
      if(path==='/api/study/review'){await new Promise(r=>releaseReview=r);reviewed=true;return send({due_at:at});}
      return send({detail:'Unexpected request'},404);
    });
    const url=server.resolvedUrls.local[0];
    const button = name => page.getByRole('button',{name,exact:true});
    const stopped = async () => assert.equal(await button('Остановить озвучивание').count(),0);
    const last = () => page.evaluate(() => window.__tts.calls.at(-1));
    const total = () => page.evaluate(() => window.__tts.calls.length);
    const cancels = () => page.evaluate(() => window.__tts.cancels);
    const token = i => page.locator('[data-pi="0"][data-ti="'+i+'"]');
    await page.goto(new URL('/books/1',url).href);
    await token(0).click();
    await button('Озвучить слово').waitFor();
    assert.equal(await total(),0);
    await button('Озвучить слово').click();
    assert.deepEqual(await last(),{text:'て',voice:'ja-a',lang:'ja-JP',rate:1});
    await button('Озвучить предложение').click();
    assert.equal((await last()).text,sentence);
    assert.equal(calls.includes('/api/translate'),false,'direct sentence speech must not request translation');
    assert.equal(await cancels(),1);
    await token(4).click();
    await stopped();
    assert.equal(await cancels(),2);
    await button('Озвучить слово').click();
    await page.getByLabel('Язык перевода').selectOption('en');
    await stopped();
    assert.equal(await cancels(),3);
    await token(0).click();
    await button('Предложение').click();
    await page.getByText('He raised his hand.',{exact:true}).waitFor();
    await button('Озвучить оригинал').click();
    assert.equal((await last()).text,sentence);
    await button('Закрыть перевод').click();
    await stopped();

    await page.getByRole('link',{name:'Озвучивание',exact:true}).click();
    const ja = page.getByRole('combobox',{name:/Голос · Японский/}), ko=page.getByRole('combobox',{name:/Голос · Корейский/});
    await ja.waitFor();
    assert.equal(await ja.locator('option').count(),3,'only two local voices + auto');
    assert.equal(await ko.isDisabled(),true);
    await ja.selectOption(JSON.stringify(['ja-b','ja-JP']));
    await page.getByRole('slider').fill('0.7');
    await button('Проверить голос · Японский').click();
    assert.deepEqual(await last(),{text:'今日は本を読みます。',voice:'ja-b',lang:'ja-JP',rate:0.7});
    await page.evaluate(() => window.__tts.finish());
    await stopped();
    await page.reload();
    await ja.waitFor();
    await page.waitForFunction(() => document.querySelectorAll('select')[0]?.value === JSON.stringify(['ja-b','ja-JP']));
    assert.equal(await page.getByRole('slider').inputValue(),'0.7');
    await button('Проверить голос · Английский').click();
    assert.equal((await last()).voice,'en');
    await button('Проверить голос · Русский').click();
    assert.equal((await last()).voice,'ru');
    await page.getByRole('link',{name:'Мой словарь',exact:true}).click();
    await button('Озвучить слово 手').click();
    assert.deepEqual(await last(),{text:'て',voice:'ja-b',lang:'ja-JP',rate:0.7});
    const koCount=await total();
    await button('Озвучить слово 책').click();
    await page.getByRole('status').filter({hasText:'Нет локального голоса'}).waitFor();
    assert.equal(await total(),koCount,'cloud-only Korean must not be used');
    await page.evaluate(() => window.__tts.addKorean());
    await button('Озвучить слово 책').click();
    assert.deepEqual(await last(),{text:'책',voice:'ko',lang:'ko-KR',rate:0.7});
    await page.locator('.vocab-entry').filter({hasText:'рука'}).getByRole('button',{name:'Озвучить контекст',exact:true}).click();
    assert.equal((await last()).text,sentence);
    await page.getByRole('link',{name:'Повторять слова'}).click();
    await button('Озвучить слово').click();
    assert.equal((await last()).text,'上げる','do not use inflected form reading for lemma');
    assert.equal(await page.getByText('поднимать',{exact:true}).count(),0);
    await button('Озвучить контекст').click();
    assert.equal((await last()).text,sentence);
    await button('Показать ответ').click();
    await button('Хорошо').click();
    await page.getByText('Сохраняем результат…').waitFor();
    await stopped();
    for(let i=0;!releaseReview && i<100;i++) await new Promise(r=>setTimeout(r,10));
    assert.ok(releaseReview,'review request received');
    releaseReview();
    await page.getByRole('heading',{name:'На данный момент всё повторено'}).waitFor();

    await page.setViewportSize({width:390,height:844});
    await page.getByRole('link',{name:'Озвучивание',exact:true}).click();
    await ja.waitFor();
    assert.ok(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth));
    await page.getByRole('link',{name:'Мой словарь',exact:true}).click();
    await button('Озвучить слово 手').waitFor();
    assert.ok(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth));
    assert.deepEqual(errors,[]);
    console.log('PASS TTS Reader, source pronunciation, no autoplay/network TTS, voice settings, local-only fallback, vocabulary, FSRS, cancellation and mobile');
  } finally { await browser?.close(); await server.close(); }
})().catch(err => {console.error(err);process.exit(1);});
