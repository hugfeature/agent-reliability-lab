// Capture a fixed, offline click. Every request is fulfilled locally or rejected.
const fs = require('node:fs')
const path = require('node:path')
const { randomUUID } = require('node:crypto')
const { chromium } = require('playwright')

async function capture() {
  const [out, mode] = process.argv.slice(2)
  if (!['intercept', 'leak', 'wrong-message'].includes(mode)) throw Error('bad mode')
  const html = fs.readFileSync(path.join(__dirname, '../../examples/errorcode_boundary/frontend/tray.html'), 'utf8')
  const browser = await chromium.launch()
  try {
    const ctx = await browser.newContext({ offline: true, serviceWorkers: 'block' })
    const base = 'https://fixture.invalid/'
    await ctx.route('**/*', route => {
      const url = route.request().url().split('#')[0]
      if (url === base) return route.fulfill({contentType: 'text/html', body: html})
      if (url === base + 'seal') return route.fulfill({status: 204})
      return route.abort()
    })
    const page = await ctx.newPage()
    page.setDefaultTimeout(5000)
    await page.goto(base + '#' + mode)
    const panel = page.locator('main')
    const subject = await panel.getAttribute('data-id')
    const attempt_id = randomUUID()
    const before = {subject, state: await panel.getAttribute('data-state'),
      facts: {occupied: Number(await panel.locator('strong').innerText()) > 0}}
    const requests = []
    ctx.on('request', r => requests.push({method: r.method(), url: r.url(), body: r.postData()}))
    await panel.getByRole('button', {name:'封存'}).click()
    await page.locator('main[data-finished="true"]').waitFor()
    const output = panel.locator('output')
    const ui = {subject, attempt_id, message: await output.innerText(),
      intercepted: await output.getAttribute('data-intercepted') === 'true'}
    const after = {subject: await panel.getAttribute('data-id'), attempt_id,
      state: await panel.getAttribute('data-state'), settled: true}
    await page.screenshot({path: path.join(out, 'screen.png')})
    await ctx.close()
    const dispatch = {subject, attempt_id, action: 'seal', requests, complete: true}
    const data = {channel:'frontend', subject, attempt_id, action:'seal', before, ui, after, dispatch}
    fs.writeFileSync(path.join(out, 'capture.json'), JSON.stringify(data, null, 2), {flag: 'wx'})
  } finally {
    await browser.close()
  }
}

capture().catch(error => { console.error(error); process.exitCode = 1 })
