import test from 'node:test';
import assert from 'node:assert/strict';
import { readFile } from 'node:fs/promises';
import { Context } from '@deepseek-ai/cordis';
import { ToolRegistry, validateJsonSchemaValue } from '@deepseek-ai/dsh-tools';
import * as plugin from './index.js';
import { invoke } from './bridge.js';

const task_json = await readFile(new URL('../../examples/patent/casefile/complete.json', import.meta.url), 'utf8');
const search_json = await readFile(new URL('../../research/patent/2026-10-05/search-record.json', import.meta.url), 'utf8');

function mount() {
  const ctx = new Context();
  // Only prompt assembly is stubbed: real Cordis lifecycle and official tool registry are used.
  ctx.provide('systemPrompt', { tools() {}, section() {} });
  new ToolRegistry(ctx);
  const fiber = ctx.plugin(plugin);
  return {ctx, fiber};
}

test('official registry mounts, dispatches, validates output and disposes', async () => {
  const {ctx, fiber} = mount();
  try {
    await ctx.fiber.await();

    const definition = ctx.tools.get('arl_patent_review');
    assert.ok(definition);
    const result = await ctx.tools.execute({name:'arl_patent_review', callId:'t1',
      arguments:{task_json, search_json}, signal:new AbortController().signal});
    assert.equal(result.isError, false, JSON.stringify(result));
    assert.equal(result.value.gate, 'DEGRADED');
    assert.equal(result.value.release_ready, false);
    assert.deepEqual(validateJsonSchemaValue(definition.output.schema, result.value, ''), []);
    assert.equal(result.value.execution_owner, 'host');
    await fiber.dispose();
    assert.equal(ctx.tools.get('arl_patent_review'), undefined);
  } finally { await ctx.fiber.dispose(); }
});

test('strict blocked remains a successful domain result', async () => {
  const {ctx} = mount();
  try {
    await ctx.fiber.await();

    const result = await ctx.tools.execute({name:'arl_patent_review', callId:'strict',
      arguments:{task_json, policy:'strict'}, signal:new AbortController().signal});
    assert.equal(result.isError, false);
    assert.equal(result.value.gate, 'BLOCKED');
  } finally { await ctx.fiber.dispose(); }
});

test('host cancellation stops an in-flight Python capability', async () => {
  const controller = new AbortController();
  const work = invoke({task_json}, controller.signal);
  controller.abort();
  await assert.rejects(work, /cancelled/);
});

test('pre-abort never starts work', async () => {
  const controller = new AbortController(); controller.abort();
  assert.throws(() => invoke({task_json}, controller.signal), {name:'AbortError'});
});

test('missing Python is infrastructure failure', async () => {
  await assert.rejects(invoke({task_json}, new AbortController().signal, '/nonexistent/arl-python'), /could not start/);
});

test('malformed domain input returns bounded blocked value', async () => {
  const result = await invoke({task_json:'not json'}, new AbortController().signal);
  assert.equal(result.gate, 'BLOCKED');
  assert.deepEqual(result.artifacts, {});
});

test('plugin unload cancels and drains active work', async () => {
  const {ctx, fiber} = mount();
  try {
    const work = ctx.tools.execute({name:'arl_patent_review', callId:'unload',
      arguments:{task_json}, signal:new AbortController().signal});
    await new Promise(resolve => setImmediate(resolve));
    await fiber.dispose();
    const result = await work;
    assert.equal(result.isError, true);
  } finally { await ctx.fiber.dispose(); }
});

const observations_json = await readFile(new URL('../../research/patent/2026-10-06/observations.json', import.meta.url), 'utf8');

test('host search tools prepare and import exact feature citations', async () => {
  const {ctx, fiber} = mount();
  try {
    await ctx.fiber.await();
    const plan = await ctx.tools.execute({name:'arl_patent_search_prepare', callId:'plan',
      arguments:{task_json, queries:['文本 去重 哈希']}, signal:new AbortController().signal});
    assert.equal(plan.isError, false);
    assert.equal(plan.value.status, 'PLANNED');
    assert.equal(plan.value.network_calls, 0);
    const imported = await ctx.tools.execute({name:'arl_patent_search_import', callId:'import',
      arguments:{task_json, observations_json}, signal:new AbortController().signal});
    assert.equal(imported.isError, false, JSON.stringify(imported));
    assert.equal(imported.value.gate, 'DEGRADED');
    assert.ok(imported.value.documents['feature-chart.md'].includes('CN103970722A'));
    assert.equal(imported.value.artifacts['search-record'].queries[0].total_hits, null);
    for (const tool of ['arl_patent_review','arl_patent_search_prepare','arl_patent_fetch_publication','arl_patent_search_import']) {
      assert.ok(ctx.tools.get(tool));
    }
    await fiber.dispose();
    assert.equal(ctx.tools.get('arl_patent_search_import'), undefined);
  } finally { await ctx.fiber.dispose(); }
});

test('public fetch rejects arbitrary URL before network activity', async () => {
  const {ctx} = mount();
  try {
    await ctx.fiber.await();
    const result = await ctx.tools.execute({name:'arl_patent_fetch_publication', callId:'bad-fetch',
      arguments:{publication_number:'http://127.0.0.1/private'}, signal:new AbortController().signal});
    assert.equal(result.isError, false);
    assert.equal(result.value.gate, 'BLOCKED');
    assert.equal(result.value.findings[0].code, 'INVALID_DOMAIN_INPUT');
  } finally { await ctx.fiber.dispose(); }
});
