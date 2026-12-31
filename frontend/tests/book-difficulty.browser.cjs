const { chromium } = require("playwright");
const assert = require("node:assert/strict");

const book = {id:1,title:"Японская книга",lang:"ja",status:"ready",visibility:"private",error:null,paragraphs_count:40,is_owner:true};
const report = {id:1,title:book.title,lang:"ja",total_paragraphs:40,sampled_paragraphs:15,requested_paragraphs:16,
  word_tokens:160,content_tokens:100,unique_lemmas:70,level_counts:{N5:60,N4:10,N3:0,N2:0,N1:0},
  levelled_tokens:70,unlevelled_tokens:30,lexical_estimate:"N5",sentences:20,mean_sentence_words:8,
  grammar_paragraphs:15,grammar_words:160,grammar_candidates:10,grammar_types:{aspect:10},grammar_per_100_words:6.25,
  saved_tokens:10,review_tokens:5,review_coverage:.05};
(async()=>{
  const {createServer}=await import("vite");
  const server=await createServer({server:{host:"127.0.0.1",port:0}});
  await server.listen();
  let browser;
  try {
    browser=await chromium.launch({executablePath:process.env.YOMU_BROWSER_EXECUTABLE});
    const page=await browser.newPage({viewport:{width:320,height:800}});
    page.setDefaultTimeout(6000);
    await page.addInitScript(()=>localStorage.setItem("token","test"));
    let requests=0, failBook=true;
    await page.route("**/api/**",route=>{
      const url=new URL(route.request().url()), send=json=>route.fulfill({json});
      switch(url.pathname) {
        case "/api/auth/me": return send({email:"reader@example.com",id:1});
        case "/api/books": return send([book]);
        case "/api/books/public": return send([]);
        case "/api/difficulty/books/1":
          if(failBook) return route.fulfill({status:503,json:{detail:"Временная ошибка"}});
          return send(report);
        case "/api/difficulty/recommendations":
          requests++;
          if(url.searchParams.get("lang")==="ja") return send({lang:"ja",considered:1,limit:8,insufficient:0,has_review_evidence:true,books:[report]});
          return send({lang:"ru",considered:1,limit:8,insufficient:0,has_review_evidence:false,books:[{...report,id:2,title:"Русская книга",lang:"ru",level_counts:{},lexical_estimate:null,levelled_tokens:0,unlevelled_tokens:100,saved_tokens:0,review_tokens:0,review_coverage:0}]});
        default: return send([]);
      }
    });
    const base=server.resolvedUrls.local[0];
    await page.goto(base);
    await page.getByRole("link",{name:"Оценить сложность"}).click();
    await page.getByRole("alert").waitFor();
    failBook=false;
    await page.getByRole("button",{name:"Повторить"}).click();
    await page.getByRole("heading",{name:book.title}).waitFor();
    await page.getByText("5.0%",{exact:true}).waitFor();
    assert.equal(await page.getByLabel("N5",{exact:true}).getAttribute("value"),"60");
    await page.getByText(/Пропущено в выборке: 1/).waitFor();
    assert.ok(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth));
    await page.getByRole("link",{name:"Подобрать книги",exact:true}).click();
    assert.equal(requests,0);
    await page.getByRole("button",{name:"Подобрать книги"}).click();
    await page.getByRole("heading",{name:book.title}).waitFor();
    await page.getByLabel("Язык книг").selectOption("ru");
    assert.equal(await page.getByRole("heading",{name:book.title}).count(),0);
    await page.getByRole("button",{name:"Подобрать книги"}).click();
    await page.getByText("Для русского нет подключённой уровневой шкалы.").waitFor();
    await page.getByText(/Порядок основан только/).waitFor();
    assert.equal(requests,2);
    assert.ok(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth));
    console.log("PASS difficulty retry, evidence, recommendation language and mobile layout");
  } finally {await browser?.close(); await server.close();}
})().catch(e=>{console.error(e);process.exitCode=1;});
