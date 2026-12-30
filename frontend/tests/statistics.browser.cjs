const {chromium} = require("playwright");
const assert = require("node:assert/strict");

(async () => {
  const {createServer} = await import("vite");
  const server = await createServer({server:{host:"127.0.0.1",port:0}});
  await server.listen();
  let browser;
  try {
    browser = await chromium.launch({executablePath:process.env.YOMU_BROWSER_EXECUTABLE});
    const page = await browser.newPage({viewport:{width:320,height:800}});
    page.setDefaultTimeout(6000);
    await page.addInitScript(()=>localStorage.setItem("token","test"));
    let marked = 0;
    await page.route("**/api/**",route=>{
      const req=route.request(), url=new URL(req.url());
      const send=json=>route.fulfill({json});
      switch(url.pathname) {
        case "/api/auth/me": return send({email:"reader@example.com",id:1});
        case "/api/books/1": return send({id:1,title:"Book",lang:"ja",status:"ready",paragraphs_count:1});
        case "/api/books/1/paragraphs": return send([{idx:0,text:"手",tokens:[{s:"手",t:"w",l:"手"}]}]);
        case "/api/statistics/books/1":
          assert.equal(req.method(),"PUT");
          marked=req.postDataJSON().paragraph;
          return send({paragraph:marked});
        case "/api/statistics": {
          const empty=url.searchParams.get("lang")==="ko";
          const days=Array.from({length:Number(url.searchParams.get("days"))},(_,i)=>({
            date:new Date(Date.UTC(2026,0,i+1)).toISOString().slice(0,10),
            added:i===0&&!empty?1:0,reviews:i===0&&!empty?4:0,recalled:i===0&&!empty?3:0
          }));
          return send({days,saved:empty?0:1,studied:0,due:0,stages:{new:0,learning:0,review:0,relearning:0,unknown:0},
            books:empty?[]:[{id:1,title:"Book",paragraph:marked,total:1}]});
        }
        default: return send([]);
      }
    });
    const base=server.resolvedUrls.local[0];
    await page.goto(base+"books/1");
    await page.locator('[data-pi="0"][data-ti="0"]').click();
    await page.getByText("Прочитано до этого абзаца").click();
    await page.getByText("Прочитано по абзац 1").waitFor();
    await page.getByText("Статистика",{exact:true}).click();
    await page.getByText("75%",{exact:true}).waitFor();
    await page.getByText(/Абзац 1 из 1/).waitFor();
    await page.getByLabel("Период активности").selectOption("7");
    await page.locator(".stats-calendar button").first().click();
    await page.getByText(/Ответов 4/).waitFor();
    assert.equal(await page.locator(".stats-calendar button").count(),7);
    assert.ok(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth));
    await page.getByLabel("Изучаемый язык").selectOption("ko");
    await page.getByText("—",{exact:true}).waitFor();
    assert.equal(await page.getByText("Book").count(),0);
    console.log("PASS statistics, filters, mobile layout and reading position");
  } finally {await browser?.close(); await server.close();}
})().catch(e=>{console.error(e);process.exitCode=1;});
