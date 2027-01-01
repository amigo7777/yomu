// npm install --no-save --package-lock=false playwright; npx playwright install chromium
const {chromium} = require("playwright");
const assert = require("node:assert/strict");

(async()=>{
  const {createServer}=await import("vite");
  const server=await createServer({server:{host:"127.0.0.1",port:0}});
  await server.listen();
  let browser;
  try {
    browser=await chromium.launch({executablePath:process.env.YOMU_BROWSER_EXECUTABLE});
    const page=await browser.newPage({viewport:{width:320,height:800}});
    page.setDefaultTimeout(6000);
    const errors=[], calls=[], planQueries=[];
    page.on("pageerror", e=>errors.push(String(e)));
    await page.addInitScript(()=>localStorage.setItem("token","test"));
    const base=server.resolvedUrls.local[0];
    const due="2026-12-30T12:00:00Z", later="2030-01-03T12:00:00Z";
    const review={item_id:1,lang:"ja",target_lang:"ru",word:"手",surface:"手",reading:"て",translation:"рука",
      context:"手を上げた。",book_id:7,trust:"dictionary",due_at:due,is_new:false,review_token:"a".repeat(64)};
    const fresh={...review,item_id:2,word:"山",surface:"山",reading:"やま",translation:"гора",context:"山を見る。",is_new:true,review_token:"b".repeat(64)};
    let answers=18, newToday=0, conflict=false;
    await page.route("**/api/**",route=>{
      const req=route.request(), url=new URL(req.url()), send=(json,status=200)=>route.fulfill({json,status});
      if(url.pathname==="/api/auth/me") return send({email:"reader@example.com",id:1});
      if(url.pathname==="/api/study/next") return send({total:3,due_count:1,next_due_at:later,card:fresh});
      if(url.pathname==="/api/learning/plan") {
        const lang=url.searchParams.get("lang"), target=url.searchParams.get("target_lang"), goal=Number(url.searchParams.get("goal"));
        planQueries.push({lang,target,goal});
        const ja=lang==="ja" && target==="ru", current=ja?answers:0, reviewDue=ja&&answers===18?1:0, newDue=ja?Math.max(1,3-newToday):0;
        const remaining=Math.max(0,goal-current), next=!ja?null:remaining===0?null:reviewDue?review:fresh;
        return send({lang,target_lang:target,local_date:"2026-12-31",goal,answers_today:current,new_today:ja?newToday:0,
          repeat_attempts:ja?20:0,recalled:ja?18:0,due_reviews:reviewDue,due_new:newDue,
          pace:ja?"expand":"cautious",action:!ja?"empty":!remaining?"goal_met":reviewDue?"review":"new",
          new_daily_limit:ja?goal/4:2,planned_reviews:Math.min(reviewDue,remaining),
          planned_new:Math.min(newDue,Math.max(0,remaining-reviewDue)),remaining_answers:remaining,
          queue:{total:ja?5:0,due_count:reviewDue+newDue,next_due_at:ja?later:null,card:next},
          reading:ja?{id:7,title:"Книга для чтения",paragraph:2,total:10}:null});
      }
      if(url.pathname==="/api/study/review") {
        const body=req.postDataJSON();
        calls.push(body);
        if(conflict) return send({detail:"stale"},409);
        answers++;
        if(body.item_id===2) newToday++;
        return send({due_at:later});
      }
      return send([]);
    });
    await page.goto(base+"study");
    await page.getByText("山を見る。",{exact:true}).waitFor(); // ordinary mode
    await page.getByRole("link",{name:"Адаптивное занятие"}).click();
    await page.getByText("18 из 20",{exact:true}).waitFor();
    await page.getByText("手を上げた。",{exact:true}).waitFor();
    assert.equal(await page.getByText("рука",{exact:true}).count(),0);
    await page.getByRole("button",{name:"Показать ответ"}).click();
    await page.getByText("рука",{exact:true}).waitFor();
    conflict=true;
    await page.getByRole("button",{name:"Хорошо"}).click();
    await page.getByRole("alert").waitFor();
    assert.equal(await page.getByText("18 из 20",{exact:true}).count(),0);
    conflict=false;
    await page.getByRole("button",{name:"Обновить очередь"}).click();
    await page.getByText("18 из 20",{exact:true}).waitFor();
    await page.getByRole("button",{name:"Показать ответ"}).click();
    await page.getByRole("button",{name:"Хорошо"}).click();
    await page.getByText("19 из 20",{exact:true}).waitFor();
    await page.getByText("山を見る。",{exact:true}).waitFor();
    assert.equal(await page.getByText("гора",{exact:true}).count(),0);
    await page.getByRole("button",{name:"Показать ответ"}).click();
    await page.getByRole("button",{name:"Легко"}).click();
    await page.getByRole("heading",{name:"Дневная цель выполнена"}).waitFor();
    await page.getByText("20 из 20",{exact:true}).waitFor();
    assert.deepEqual(calls.map(c=>[c.item_id,c.target_lang,c.review_token,c.rating]),
      [[1,"ru",review.review_token,"good"],[1,"ru",review.review_token,"good"],[2,"ru",fresh.review_token,"easy"]]);
    assert.equal(await page.getByRole("button",{name:"Показать ответ"}).count(),0);
    assert.ok(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth));
    assert.equal(await page.getByRole("link",{name:"Книга для чтения"}).getAttribute("href"),"/books/7");
    await page.getByLabel("Дневная цель").selectOption("40");
    await page.getByText("20 из 40",{exact:true}).waitFor();
    await page.getByLabel("Язык оригинала").selectOption("ru");
    await page.getByRole("heading",{name:"Нет карточек для выбранных языков"}).waitFor();
    assert.equal(await page.getByLabel("Язык перевода").inputValue(),"en");
    assert.equal(await page.getByText("Книга для чтения",{exact:true}).count(),0);
    assert.ok(planQueries.some(q=>q.lang==="ru" && q.target==="en" && q.goal===40));
    await page.getByRole("link",{name:"Подобрать книги по моему словарю"}).click();
    await page.getByLabel("Язык книг").waitFor();
    assert.equal(await page.getByLabel("Язык книг").inputValue(),"ru");
    assert.deepEqual(errors,[]);
    console.log("PASS adaptive plan refresh, stale answer recovery, goal, language pair, reading and 320px layout");
  } finally {await browser?.close(); await server.close();}
})().catch(e=>{console.error(e);process.exitCode=1;});
