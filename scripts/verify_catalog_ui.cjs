'use strict';
// Same capture path, fresh invented markup and offline routing. Never contacts the public site.
const { chromium } = require('playwright');
const { observe } = require('../arl/browser/catalog.cjs');
const fs = require('node:fs');
const path = require('node:path');

async function run() {
  const dir = process.argv[2];
  const plan = JSON.parse(fs.readFileSync(path.join(dir, 'plan.json'), 'utf8'));
  if (plan.mode !== 'fixture') throw new Error('not an offline fixture');
  const browser = await chromium.launch({headless:true});
  try {
    const context = await browser.newContext({
      offline:true, javaScriptEnabled:false, acceptDownloads:false, serviceWorkers:'block'
    });
    await context.route('**/*', r => r.abort());
    const page = await context.newPage();
    page.setDefaultTimeout(3500);
    const menu = plan.menu.map(([name, url]) => '<a href="' + url + '">' + name + '</a>').join(' ');
    const detail = '/catalogue/rain-at-sea_49/index.html';
    const accessed = [];
    await observe(page, dir, plan, async route => {
      const url = route.request().url();
      const current = plan.menu.find(([, href]) => href === url);
      const body = current ? menu + '<h1>' + current[0] + '</h1><article><h3><a href="' + detail +
        '" title="Rain at Sea">Rain at Sea</a></h3><p>£19.80</p></article>' :
        new URL(url).pathname === detail ? '<div><h1>Rain at Sea</h1><p>£19.80</p></div>' : menu;
      accessed.push(url);
      return route.fulfill({contentType:'text/html; charset=utf-8', body});
    });
    if (accessed.length !== 6) throw new Error('unexpected request count');
  } finally {
    await browser.close();
  }
}
run().catch(error => {console.error(error); process.exitCode = 2;});
