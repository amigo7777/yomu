// npm install --no-save --package-lock=false playwright; npx playwright install chromium
// node tests/grammar-reference.browser.cjs
const { chromium } = require('playwright');
const assert = require('node:assert/strict');

(async () => {
  const { createServer } = await import('vite');
  const server = await createServer({ server: { host: '127.0.0.1', port: 0 } });
  await server.listen();
  let browser;
  try {
    browser = await chromium.launch({ headless:true,
      ...(process.env.YOMU_BROWSER_EXECUTABLE ? {executablePath:process.env.YOMU_BROWSER_EXECUTABLE} : {}) });
    const page = await browser.newPage({ viewport:{width:1280,height:850} });
    const errors = [];
    page.on('pageerror', e => errors.push(String(e)));
    const ref = (id,title,kind,level,src,ru,overrides={}) => ({
      reference_id:id,title,kind,level,explanation:"Правило: "+title,examples:[{src,ru}],
      aliases:[],pattern_ids:[],source:"seed",review_status:"auto",...overrides,
    });
    const copula = ref("item:な@助動詞","な — определительная форма связки","auxiliary","N5","静かな谷","Тихая долина",{review_status:"reviewed"});
    const particle = ref("item:な","な — запрет","particle","N4","行くな。","Не ходи.");
    const aspect = ref("pattern:aspect","〜ている / 〜ています — действие или состояние","pattern",null,"雨が降っていた。","Шёл дождь.",{
      aliases:["ていた","ています","でいます","ていませんでした"],
      pattern_ids:["aspect","aspect_past","aspect_negative","aspect_past_negative"],
      forms:[{label:"Непрошедшее",plain:"ている / でいる",polite:"ています / でいます"},
        {label:"Прошедшее",plain:"ていた / でいた",polite:"ていました / でいました"},
        {label:"Отрицание",plain:"ていない / でいない",polite:"ていません / でいません"},
        {label:"Отрицание в прошлом",plain:"ていなかった / でいなかった",polite:"ていませんでした / でいませんでした"}],
    });
    const ko = ref("item:은","은 / 는 — тема","particle","TOPIK1","저는 학생입니다.","Я студент.",{aliases:["는"]});
    const passive = ref("pattern:en_passive","Passive voice","pattern",null,"The letter was written.","Письмо написано.",{pattern_ids:["en_past_simple_passive"]});
    const ru = ref("pattern:ru_compound_future","Составное будущее время","pattern",null,"Я буду читать.","",{pattern_ids:["ru_compound_future"]});
    const catalogs = {ja:[copula,particle,aspect],ko:[ko],en:[passive],ru:[ru]};
    const text = "静かな谷。雨が降っていた。";
    const token = (s,l=s,p="名詞") => ({s,t:"w",l,p,pl:"слово",r:"",ro:""});
    const tokens = [token("静か"),token("な","だ","助動詞"),token("谷"),{s:"。",t:"x"},token("雨"),token("が"),token("降っていた","降る"),{s:"。",t:"x"}];
    const calls = [];
    let fail = false, rejectMismatch = false;
    await page.addInitScript(() => {
      localStorage.setItem("token","mock");
      const voice = {voiceURI:"jp",name:"JP",lang:"ja-JP",localService:true,default:true};
      const synth = new EventTarget();
      window.__utterances = [];
      synth.getVoices = () => [voice];
      synth.speak = utterance => {window.__utterances.push({text:utterance.text,lang:utterance.lang}); utterance.onend?.();};
      synth.cancel = () => {};
      Object.defineProperty(window,"speechSynthesis",{value:synth,configurable:true});
      Object.defineProperty(window,"SpeechSynthesisUtterance",{value:class {constructor(text){this.text=text;}},configurable:true});
    });
    await page.route("**/api/**",async route=>{
      const req=route.request(), url=new URL(req.url()), path=url.pathname;
      calls.push(path);
      const send = (data,status=200) => route.fulfill({status,json:data});
      if(path==="/api/auth/me") return send({id:1,email:"test@example.com"});
      if(path==="/api/grammar"){
        const lang=url.searchParams.get("lang");
        if(fail){return send({detail:"Временная ошибка"},503);}
        if(rejectMismatch){return send({lang:"ko", explanation_lang:"ru",entries:[ko]});}
        return send({lang,explanation_lang:"ru",entries:catalogs[lang]});
      }
      if(path==="/api/books/1") return send({id:1,title:"Грамматика",lang:"ja",visibility:"private",status:"ready",error:null,paragraphs_count:1,is_owner:false,created_at:"2026-12-17"});
      if(path==="/api/books/1/paragraphs") return send([{idx:0,text,tokens}]);
      if(path==="/api/vocab/keys")return send([]);
      if(path==="/api/lookup"){
        const b=req.postDataJSON();
        return send({kind:"grammar",source:"kb",trust:"curated",title:b.token.s,lemma:b.token.l,reading:null,
          romanization:null,pos:"связка",source_lang:"ja",target_lang:b.target_lang,translation_lang:null,
          supplemental_glosses:[],translation:null,level:"N5",grammar:copula,name:null,entries:[],parts:[],kanji:[],notice:null});
      }
      if(path==="/api/lookup/expressions"){const b=req.postDataJSON();return send({source_lang:b.lang,target_lang:b.target_lang,source_start:b.source_start,source_end:b.source_end,offset_encoding:"unicode_codepoint",expressions:[]});}
      if(path==="/api/translate"){const b=req.postDataJSON();return send({source_lang:"ja",target_lang:b.target_lang,translation:"Шёл дождь.",source:"madlad",level:"N5",notes:[],tip:"",explained:false,words:[],
        grammar_patterns:[{id:"aspect_past",pattern:"ていた",surface:"ていた",start:4,end:7,meaning:"Действие в прошлом",status:"candidate"}]});}
      return send({detail:"Unexpected request"},404);
    });
    const url=server.resolvedUrls.local[0];
    const navigate = path => page.goto(new URL(path,url).href);
    const lesson = page.getByRole("region",{name:"Статья справочника"});
    const lang = page.getByLabel("Изучаемый язык");
    await navigate("/grammar?lang=ja");
    await page.getByRole("link",{name:/な — определительная/}).waitFor();
    assert.equal(calls.includes("/api/translate"),false);
    await page.getByLabel("Поиск по грамматике").fill("ТИХАЯ долина");
    assert.equal(await page.getByRole("link",{name:/な — запрет/}).count(),0);
    await page.getByRole("link",{name:/な — определительная/}).click();
    await lesson.getByText("Проверено человеком",{exact:true}).waitFor();
    await lesson.getByRole("button",{name:"Озвучить пример 1"}).click();
    assert.deepEqual(await page.evaluate(()=>window.__utterances),[{text:"静かな谷",lang:"ja-JP"}]);
    await page.reload();
    await lesson.getByText("Тихая долина",{exact:true}).waitFor();
    await page.getByLabel("Категория").selectOption("particle");
    assert.equal(await page.getByRole("link",{name:/な — определительная/}).count(),0);
    await page.getByLabel("Уровень").selectOption("N5");
    await page.getByText("По выбранным условиям ничего не найдено.").waitFor();
    await lang.selectOption("ko");
    await page.getByRole("link",{name:/은 \/ 는/}).waitFor();
    assert.equal(await page.getByLabel("Поиск по грамматике").inputValue(),"");
    await page.getByLabel("Поиск по грамматике").fill("는");
    await page.getByRole("link",{name:/은 \/ 는/}).click();
    await lesson.getByText("Я студент.",{exact:true}).waitFor();
    await navigate("/grammar?lang=ja");
    await page.getByLabel("Поиск по грамматике").fill("〜ています");
    await page.getByRole("link",{name:/〜ている/}).click();
    await lesson.getByRole("table",{name:"Формы конструкции"}).waitFor();
    await lesson.getByRole("cell",{name:"ていませんでした / でいませんでした"}).waitFor();
    for (const id of ["aspect_past","aspect_past_negative"]) {
      await navigate("/grammar?lang=ja&entry=pattern%3A"+id);
      await lesson.getByRole("table",{name:"Формы конструкции"}).waitFor();
      assert.equal(await lesson.getByRole("row").count(),5);
    }
    await page.setViewportSize({width:320,height:844});
    assert.ok(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth),"Aspect table overflows mobile");
    await page.setViewportSize({width:1280,height:850});
    await navigate("/grammar?lang=en&entry=pattern%3Aen_past_simple_passive");
    await lesson.getByText("Письмо написано.",{exact:true}).waitFor();
    await navigate("/grammar?lang=ru&entry=pattern%3Aru_compound_future");
    await lesson.getByText("Я буду читать.",{exact:true}).waitFor();
    await page.getByRole("link",{name:"Закрыть статью"}).click();
    // Router navigation commits asynchronously. Wait for the observable
    // closed state instead of racing the React render on a fast CI runner.
    await lesson.waitFor({state:"detached"});
    await page.getByText("Выберите правило, чтобы увидеть объяснение и примеры.").waitFor();
    assert.equal(new URL(page.url()).searchParams.has("entry"),false);
    await navigate("/grammar?lang=ja&entry=item%3Aunknown");
    await page.getByText(/Статья по этой конструкции пока недоступна/).waitFor();
    fail=true;
    await lang.selectOption("en");
    await page.getByRole("alert").filter({hasText:"Временная ошибка"}).waitFor();
    fail=false;
    await page.getByRole("button",{name:"Повторить запрос"}).click();
    await page.getByRole("link",{name:"Passive voice"}).waitFor();
    rejectMismatch=true;
    await lang.selectOption("ru");
    await page.getByRole("alert").filter({hasText:"данные другого языка"}).waitFor();
    rejectMismatch=false;
    await page.getByRole("button",{name:"Повторить запрос"}).click();
    await page.getByRole("link",{name:"Составное будущее время"}).waitFor();

    await navigate("/books/1");
    await page.locator('[data-pi="0"][data-ti="1"]').click();
    const cardLink=page.getByRole("link",{name:/Открыть в справочнике/});
    await cardLink.waitFor();
    const href=await cardLink.getAttribute("href");
    assert.equal(new URL(href,url).searchParams.get("entry"),copula.reference_id);
    assert.equal(await cardLink.getAttribute("target"),"_blank");
    await page.getByRole("button",{name:"Абзац",exact:true}).click();
    const patternLink=page.getByRole("link",{name:/Открыть в справочнике/}).filter({hasText:"Открыть"});
    await page.getByText("Распознанные конструкции").waitFor();
    assert.ok((await patternLink.evaluateAll(links=>links.map(a=>a.href))).some(h=>new URL(h).searchParams.get("entry")==="pattern:aspect_past"));
    await page.setViewportSize({width:390,height:844});
    await navigate("/grammar?lang=ja&entry="+encodeURIComponent(copula.reference_id));
    await lesson.getByText("Тихая долина",{exact:true}).waitFor();
    for (const width of [320,390,768,1024,1440]) {
      await page.setViewportSize({width,height:844});
      assert.ok(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth), "Horizontal overflow at "+width);
    }
    await page.getByLabel("Поиск по грамматике").focus();
    await page.keyboard.press("Tab");
    assert.equal(await page.getByLabel("Категория").evaluate(el=>el===document.activeElement),true);
    if(process.env.YOMU_SCREENSHOTS_DIR) {
      await page.screenshot({path:process.env.YOMU_SCREENSHOTS_DIR+"/grammar-desktop.png"});
      await page.setViewportSize({width:390,height:844});
      await page.screenshot({path:process.env.YOMU_SCREENSHOTS_DIR+"/grammar-mobile.png"});
    }
    assert.deepEqual(errors,[]);
    console.log("PASS grammar reference languages, search/filter, exact deep links, example TTS, error recovery, Reader links, mobile layout");
  } finally { await browser?.close(); await server.close(); }
})().catch(err=>{console.error(err);process.exit(1);});
