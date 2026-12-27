'use strict';
// Optional read-only experiment. No URL, click selector or session supplied by a task.
const fs = require('node:fs');
const path = require('node:path');
const crypto = require('node:crypto');
const { chromium } = require('playwright');
const origin = 'https://books.toscrape.com';
const category = /^\/catalogue\/category\/books\/[a-z0-9-]+_\d+\/index\.html$/;
const product = /^\/catalogue\/[a-z0-9-]+_\d+\/index\.html$/;

function allowed(url, pattern) {
  const u = new URL(url);
  return u.origin === origin && u.href === origin + u.pathname && pattern.test(u.pathname);
}

async function fetchOnce(route) {
  try {
    const response = await route.fetch({maxRedirects: 0, timeout: 10000});
    if (response.status() !== 200) return route.abort();
    return route.fulfill({response});
  } catch {
    return route.abort();
  }
}

async function observe(page, out, plan, forward = fetchOnce) {
  let permitted = origin + '/';
  let budget = 6;
  let styles = 18;
  const log = [];
  // Exactly one document per intended navigation. No subframes, forms, scripts or redirects.
  await page.route('**/*', route => {
    const r = route.request();
    if (r.method() !== 'GET' || r.redirectedFrom() || r.frame() !== page.mainFrame()) return route.abort();
    if (r.resourceType() === 'stylesheet' && styles-- > 0 && allowed(r.url(), /^\/static\/[a-zA-Z0-9_./-]+\.css$/)) {
      return forward(route);
    }
    if (!r.isNavigationRequest() || r.url() !== permitted || budget <= 0) return route.abort();
    permitted = null;
    budget--;
    return forward(route);
  });
  const shots = path.join(out, 'shots');
  fs.mkdirSync(shots);
  const snapshot = async () => {
    const png = await page.screenshot({timeout: 5000, fullPage: true});
    const shot = crypto.createHash('sha256').update(png).digest('hex');
    if (!fs.existsSync(path.join(shots, shot + '.png'))) {
      fs.writeFileSync(path.join(shots, shot + '.png'), png, {flag: 'wx'});
    }
    return shot;
  };
  async function navigate(link, target) {
    permitted = target;
    const [resp] = await Promise.all([
      page.waitForResponse(r => r.url() === target && r.request().isNavigationRequest()
        && r.request().frame() === page.mainFrame()),
      link.click()
    ]);
    await page.waitForLoadState('domcontentloaded');
    if (resp.status() !== 200 || page.url() !== target) throw new Error('document mismatch');
    log.push({url: page.url(), status: resp.status(), method: resp.request().method()});
  }

  const home = await page.goto(origin + '/', {waitUntil: 'domcontentloaded'});
  if (home.status() !== 200 || page.url() !== origin + '/') throw new Error('home unavailable');
  const menu = await page.evaluate(() => Array.from(document.links)
    .filter(a => a.href.includes('/catalogue/category/books/') && a.getClientRects().length)
    .slice(0,10).map(a => [a.innerText.trim(), a.href]));
  if (menu.length !== 10 || menu.some(([label, url], i) =>
    !allowed(url, category) || label !== plan.menu[i][0] || url !== plan.menu[i][1])) {
    throw new Error('menu has changed since registration');
  }
  const homeShot = await snapshot();
  const visits = [];
  for (const i of plan.steps) {
    const [label, url] = menu[i];
    const link = page.getByRole('link', {name: label, exact: true});
    if (await link.evaluate(a => a.href) !== url) throw new Error('wrong destination');
    await navigate(link, url);
    const heading = page.locator('h1:visible');
    await heading.waitFor();
    const cards = await page.locator('article h3 a:visible').count();
    visits.push({heading: (await heading.innerText()).trim(), cards, shot: await snapshot()});
  }
  const card = page.locator('article:visible').first();
  const link = card.locator('h3 a:visible');
  const url = await link.evaluate(a => a.href);
  if (!allowed(url, product)) throw new Error('unexpected detail URL');
  const price = async locator => {
    const amounts = (await locator.innerText()).match(/£\d+\.\d{2}\b/g) || [];
    if (amounts.length !== 1) throw new Error('missing or ambiguous displayed price');
    return amounts[0];
  };
  const listing = {url, title: await link.getAttribute('title'), amount: await price(card)};
  await navigate(link, url);
  const heading = page.locator('h1:visible');
  const detail = {url: page.url(), title: (await heading.innerText()).trim(),
                  amount: await price(heading.locator('..')), shot: await snapshot()};
  if (budget !== 0) throw new Error('unexpected navigation count');
  const record = {run_id: plan.run_id, mode: plan.mode, homeShot, menu, visits, log, listing, detail};
  fs.writeFileSync(path.join(out, 'observation.json'), JSON.stringify(record), {flag: 'wx'});
}

async function main() {
  const [flag, out] = process.argv.slice(2);
  if (flag !== '--allow-network') throw new Error('explicit network opt-in required');
  const plan = JSON.parse(fs.readFileSync(path.join(out, 'plan.json'), 'utf8'));
  if (plan.mode !== 'public' || plan.steps.join(',') !== '0,1,4,0') throw new Error('bad plan');
  const browser = await chromium.launch({headless:true});
  try {
    const context = await browser.newContext({javaScriptEnabled:false, serviceWorkers:'block',
                                              acceptDownloads:false});
    // Isolate popups and unexpected resources, including any other origin.
    await context.route('**/*', r => r.abort());
    const page = await context.newPage();
    page.setDefaultTimeout(10000);
    const statuses = [];
    page.on('response', r => {
      if (r.request().isNavigationRequest()) statuses.push(r.status());
    });
    try {
      await observe(page, out, plan);
    } catch (error) {
      const phase = ['menu has changed since registration', 'wrong destination',
        'document mismatch', 'home unavailable', 'unexpected navigation count',
        'unexpected detail URL', 'missing or ambiguous displayed price'].includes(error.message)
        ? error.message : (error.name === 'TimeoutError' ? 'timeout' : 'capture failed');
      fs.writeFileSync(path.join(out, 'failure.json'), JSON.stringify({phase, statuses}));
      throw error;
    }
    if (context.pages().length !== 1) throw new Error('unexpected tab');
  } finally {
    await browser.close();
  }
}

module.exports = {observe};
if (require.main === module) main().catch(() => { process.exitCode = 2; });
