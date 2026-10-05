'use strict';
// Only called by the fixed Python adapter. The plan contains no executable commands.
const fs = require('node:fs');
const path = require('node:path');
const planPath = process.argv[2];
const output = process.argv[3];

function writeJson(file, value) {
  fs.writeFileSync(file, JSON.stringify(value, null, 2) + '\n');
}

function locate(page, spec) {
  if (spec.by === 'test_id') return page.getByTestId(spec.value);
  if (spec.by === 'role') return page.getByRole(spec.value, { name: spec.name, exact: true });
  if (spec.by === 'label') return page.getByLabel(spec.value, { exact: true });
  if (spec.by === 'css') return page.locator(spec.value);
  throw new Error('Unsupported locator');
}

async function executeStep(page, step, timeout) {
  const locator = locate(page, step.locator);
  if (step.action === 'fill') { await locator.fill(step.value); return { passed: true }; }
  if (step.action === 'click') { await locator.click(); return { passed: true }; }
  if (step.action === 'select') { await locator.selectOption(step.value); return { passed: true }; }
  if (step.action === 'check') { await locator.check(); return { passed: true }; }
  if (step.action === 'uncheck') { await locator.uncheck(); return { passed: true }; }
  const deadline = Date.now() + timeout;
  let observed = null;
  do {
    const count = await locator.count();
    if (count > 1) throw new Error('Ambiguous locator');
    if (count === 1) {
      if (step.action === 'assert_text') observed = await locator.innerText({ timeout });
      else if (step.action === 'assert_value') observed = await locator.inputValue({ timeout });
      else if (step.action === 'assert_visible') observed = await locator.isVisible();
      else if (step.action === 'assert_enabled') observed = await locator.isEnabled({ timeout });
      else throw new Error('Unsupported assertion');
      if (observed === step.expected) return { passed: true, observed };
    }
    // Missing locators do not satisfy an assertion of false.
    if (Date.now() >= deadline) break;
    await new Promise(resolve => setTimeout(resolve, 40));
  } while (Date.now() <= deadline);
  return { passed: false, observed };
}

async function main() {
  const { chromium } = require('playwright');
  const plan = JSON.parse(fs.readFileSync(planPath, 'utf8'));
  const browser = await chromium.launch({ headless: true });
  const result = { backend: 'playwright-chromium', browser_version: browser.version(),
                   cases: [], error: null };
  let stop = false;
  try {
    for (const item of plan.cases) {
      if (stop) {
        result.cases.push({ id: item.id, status: 'SKIPPED', steps: [] });
        continue;
      }
      const caseDir = path.join(output, item.id);
      fs.mkdirSync(caseDir);
      const context = await browser.newContext({ viewport: { width: 960, height: 720 },
        offline: true, serviceWorkers: 'block', acceptDownloads: false });
      await context.route('**/*', route => route.abort());
      await context.tracing.start({ screenshots: true, snapshots: true, sources: false });
      const page = await context.newPage();
      page.setDefaultTimeout(plan.action_timeout_ms);
      const outcome = { id: item.id, status: 'PASSED', steps: [], dom_truncated: false };
      fs.writeFileSync(path.join(caseDir, 'actions.jsonl'), '');
      try {
        await page.setContent(plan.html, { waitUntil: 'domcontentloaded', timeout: plan.action_timeout_ms });
        for (const [index, step] of item.steps.entries()) {
          const started = Date.now();
          let status = 'FAILED', observed = null, errorType = null;
          try {
            const response = await executeStep(page, step, plan.action_timeout_ms);
            status = response.passed ? 'PASSED' : 'FAILED';
            observed = response.observed ?? null;
          } catch (error) { errorType = error.name || 'Error'; }
          const event = { index: index + 1, action: step.action, locator: step.locator,
            expected: step.expected ?? null, observed, status, error_type: errorType,
            elapsed_ms: Date.now() - started };
          outcome.steps.push(event);
          fs.appendFileSync(path.join(caseDir, 'actions.jsonl'), JSON.stringify(event) + '\n');
          if (status === 'FAILED') {
            outcome.status = 'FAILED';
            // Fast continues after assertion failures only. Failed actions invalidate later steps.
            if (plan.execution_policy === 'reliable' || !step.action.startsWith('assert_')) break;
          }
        }
      } catch (error) {
        outcome.status = 'FAILED';
        outcome.error_type = error.name || 'Error';
      } finally {
        await page.screenshot({ path: path.join(caseDir, 'final.png'), timeout: 3000 });
        const dom = await page.content();
        outcome.dom_truncated = dom.length > 1024 * 1024;
        fs.writeFileSync(path.join(caseDir, 'dom.html'), dom.slice(0, 1024 * 1024));
        await context.tracing.stop({ path: path.join(caseDir, 'trace.zip') });
        await context.close();
      }
      result.cases.push(outcome);
      writeJson(path.join(output, 'results.json'), result);
      if (outcome.status === 'FAILED' && plan.execution_policy === 'reliable') stop = true;
    }
    writeJson(path.join(output, 'results.json'), result);
  } finally { await browser.close(); }
}

main().catch(error => {
  writeJson(path.join(output, 'results.json'), { error: error.name || 'Error',
    message: 'Browser setup/execution failed. Check dependency and browser installation.', cases: [] });
  process.exitCode = 2;
});
