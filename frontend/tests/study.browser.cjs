// npm install --no-save --package-lock=false playwright; npx playwright install chromium
// node tests/study.browser.cjs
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
    const at = '2030-01-01T10:00:00Z', later = '2030-01-02T10:00:00Z';
    const base = { item_id: 1, lang: 'ja', word: '手', surface: '手', reading: 'て',
      book_id: 1, trust: 'dictionary', due_at: at, is_new: true };
    const cards = [
      { ...base, target_lang: 'ru', translation: 'рука', context: '手を上げた。', review_token: 'a'.repeat(64) },
      { ...base, target_lang: 'en', translation: 'hand', context: '手が痛い。', review_token: 'b'.repeat(64) },
    ];
    const reviewed = new Set();
    const calls = [];
    let conflict = false, releaseReview;
    await page.addInitScript(() => localStorage.setItem('token', 'mock'));
    await page.route('**/api/**', async route => {
      const req = route.request(), url = new URL(req.url());
      const send = (data, status = 200) => route.fulfill({ status, json: data });
      if (url.pathname === '/api/auth/me') return send({ id: 1, email: 'test@example.com' });
      if (url.pathname === '/api/vocab') return send([]);
      if (url.pathname === '/api/study/next') {
        const lang = url.searchParams.get('lang'), target = url.searchParams.get('target_lang');
        const selected = cards.filter(c => (!lang || c.lang === lang) && (!target || c.target_lang === target));
        const due = selected.filter(c => !reviewed.has(c.target_lang));
        return send({ total: selected.length, due_count: due.length, card: due[0] ?? null,
          next_due_at: selected.some(c => reviewed.has(c.target_lang)) ? later : null });
      }
      if (url.pathname === '/api/study/review') {
        const body = req.postDataJSON();
        calls.push(body);
        if (conflict) return send({ detail: 'stale' }, 409);
        await new Promise(resolve => { releaseReview = resolve; });
        reviewed.add(body.target_lang);
        return send({ due_at: later });
      }
      return send({ detail: 'unexpected request' }, 404);
    });
    const url = server.resolvedUrls.local[0];
    await page.goto(new URL('/vocab', url).href);
    await page.getByRole('link', { name: 'Повторять слова' }).click();
    await page.getByText('手を上げた。', { exact: true }).waitFor();
    assert.equal(await page.getByText('рука', { exact: true }).count(), 0);
    assert.equal(await page.getByRole('button', { name: 'Хорошо' }).count(), 0);
    const source = page.getByLabel('Язык оригинала'), target = page.getByLabel('Язык перевода');
    await source.selectOption('ja');
    await target.selectOption('en');
    await page.getByText('手が痛い。', { exact: true }).waitFor();
    await page.getByRole('button', { name: 'Показать ответ' }).click();
    await page.getByText('hand', { exact: true }).waitFor();
    await page.getByRole('button', { name: 'Хорошо' }).click();
    await page.getByText('Сохраняем результат…').waitFor();
    assert.equal(await page.getByRole('button', { name: 'Хорошо' }).isDisabled(), true);
    assert.equal(await target.isDisabled(), true);
    assert.equal(calls.length, 1);
    assert.deepEqual(calls[0], { item_id: 1, target_lang: 'en', review_token: 'b'.repeat(64), rating: 'good' });
    releaseReview();
    await page.getByRole('heading', { name: 'На данный момент всё повторено' }).waitFor();
    assert.equal(await page.getByText('hand', { exact: true }).count(), 0);

    await target.selectOption('ru');
    await page.getByText('手を上げた。', { exact: true }).waitFor();
    await page.getByRole('button', { name: 'Показать ответ' }).click();
    await page.getByText('рука', { exact: true }).waitFor();
    conflict = true;
    await page.getByRole('button', { name: 'Не помню' }).click();
    await page.getByRole('alert').filter({hasText: 'Карточка уже изменилась. Обновите очередь.'}).waitFor();
    await page.getByRole('button', { name: 'Обновить очередь' }).click();
    await page.getByText('手を上げた。', { exact: true }).waitFor();
    assert.equal(await page.getByText('рука', { exact: true }).count(), 0);

    await page.setViewportSize({ width: 390, height: 844 });
    await page.getByRole('button', { name: 'Показать ответ' }).click();
    await page.getByText('рука', { exact: true }).waitFor();
    assert.ok(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth));
    await source.selectOption('ru');
    assert.equal(await target.inputValue(), 'all');
    await page.getByRole('heading', { name: 'Нет карточек для выбранных языков' }).waitFor();
    assert.deepEqual(errors, []);
    console.log('PASS study navigation, hidden answer, target filters, context, review, stale recovery, mobile and empty state');
  } finally { await browser?.close(); await server.close(); }
})().catch(err => { console.error(err); process.exit(1); });
