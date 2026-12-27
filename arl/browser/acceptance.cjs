'use strict';
// Fixed runner for the synthetic paper-boat app. No user sessions or external traffic.
const fs = require('node:fs');
const path = require('node:path');
const crypto = require('node:crypto');
const { chromium } = require('playwright');
const { app, run_id, visits } = JSON.parse(fs.readFileSync(process.argv[2], 'utf8'));
const out = process.argv[3];
const origin = 'https://paper-boat.invalid';
const log = path.join(out, 'browser.jsonl');
const hash = crypto.createHash('sha256');
const consumed = new Set();
let seq = 0;

function emit(kind, step, fields) {
  const row = { run_id, seq: ++seq, kind, tab: step.tab, visit: step.visit, at_ms: Date.now(), ...fields };
  const line = JSON.stringify(row) + '\n';
  fs.appendFileSync(log, line);
  hash.update(line);
  return seq;
}

async function serve(route) {
  const req = route.request();
  const url = new URL(req.url());
  if (url.origin !== origin || req.method() !== 'GET') return route.abort();
  if (req.isNavigationRequest() && url.pathname === '/') {
    return route.fulfill({contentType: 'text/html; charset=utf-8', body: app});
  }
  const inspect = /^\/inspect\/([\w-]+)$/.exec(url.pathname);
  if (inspect) {
    const id = inspect[1];
    const catalogue = new Map([
      ['B4', {availability: 'READY', location: 'A-12', condition: 'GOOD', deposit: '35'}],
      ['B5', {availability: 'ON_LOAN', location: 'B-01'}],
    ]);
    const field = req.headers()['x-action'];
    const item = catalogue.get(id) || {};
    const value = Object.hasOwn(item, field) ? item[field] : 'UNKNOWN';
    return route.fulfill({json: {id, field, value, ticket: req.headers()['x-ticket']}});
  }
  const match = /^\/lookup\/([\w-]+)$/.exec(url.pathname);
  if (!match) return route.abort();
  const id = match[1];
  const status = new Map([['P7', 'OPEN'], ['P8', 'CLOSED']]).get(id) || 'UNKNOWN';
  return route.fulfill({json: {id, status, ticket: req.headers()['x-ticket']}});
}

async function observe(page, step) {
  const target = origin + step.path;
  emit('nav', step, {target});
  await page.goto(target, {waitUntil: 'domcontentloaded'});
  await page.waitForFunction(() => document.body.dataset.ready === location.hash);
  const panels = page.locator('section:visible');
  const visible = await panels.evaluateAll(nodes => nodes.map(n => n.dataset.marker));
  const url = page.url();
  const png = await page.screenshot();
  if (url !== page.url()) throw new Error('navigation during capture');
  const shot = crypto.createHash('sha256').update(png).digest('hex');
  fs.writeFileSync(path.join(out, 'shots', shot + '.png'), png);
  const blockers = await page.locator('[role=alert]:visible, dialog:visible').allTextContents();
  emit('view', step, {url, visible, shot, blockers, load: visible.length ? 'ready' : 'not_found'});
  if (visible.length !== 1 || blockers.length) return;
  for (const key of step.actions) await interact(page, panels, step, key);
}

async function interact(page, panels, step, key) {
  // Only action identifiers admitted by the fixed Python adapter reach this selector.
  const button = panels.locator('button[data-action="' + key + '"]');
  const ticket = await button.getAttribute('data-ticket');
  const selector = await button.getAttribute('data-action');
  if (!ticket || !selector) throw new Error('unbound interaction');
  const output = panels.locator('output');
  if (consumed.has(ticket) || (await output.getAttribute('data-ticket')) === ticket) {
    const error = new Error('reused correlation token');
    error.name = 'StaleTicket';
    throw error;
  }
  consumed.add(ticket);
  // Each click must produce a fresh output for this response only.
  const [response] = await Promise.all([
    page.waitForResponse(r => r.request().headers()['x-ticket'] === ticket),
    button.click()
  ]);
  const action_seq = emit('action', step, {event: 'click', selector});
  const req = response.request();
  const request_seq = emit('request', step, {
    action_seq, link: 'observed', action_key: req.headers()['x-action'],
    method: req.method(), url: req.url(), object_ref: new URL(req.url()).pathname.split('/').at(-1)
  });
  emit('response', step, {request_seq, status: response.status()});
  await page.waitForFunction(t => document.querySelector('section:not([hidden]) output')?.dataset.ticket === t, ticket);
  const projection = {run_id, request_seq, object_ref: await output.getAttribute('data-object'),
                      field: (await output.getAttribute('data-field')) || 'status',
                      via: 'ui', value: await output.innerText()};
  if (await output.getAttribute('data-ticket') !== ticket) throw new Error('output changed during observation');
  emit('observe', step, {...projection, fresh: true, projection});
}

async function main() {
  const browser = await chromium.launch({headless: true});
  const tabs = new Map();
  const errors = [];
  try {
    const context = await browser.newContext({offline: true, serviceWorkers: 'block', acceptDownloads: false});
    await context.route('**/*', serve);
    for (const [index, input] of visits.entries()) {
      const step = {...input, visit: String(index + 1)};
      if (!tabs.has(step.tab)) {
        const page = await context.newPage();
        page.setDefaultTimeout(3500);
        page.on('pageerror', error => errors.push(error.name));
        page.on('crash', () => errors.push('crash'));
        tabs.set(step.tab, page);
      }
      await observe(tabs.get(step.tab), step);
      if (errors.length || context.pages().length !== tabs.size) throw new Error('incomplete observation');
    }
    await context.close();
    fs.writeFileSync(path.join(out, 'browser-end.json'), JSON.stringify({
      run_id, count: seq, sha256: hash.digest('hex'), browser_version: browser.version()
    }), {flag: 'wx'});
  } finally {
    await browser.close();
  }
}

main().catch(error => {
  fs.writeFileSync(path.join(out, 'browser-error.json'), JSON.stringify({run_id, type: error.name}));
  process.exitCode = 2;
});
