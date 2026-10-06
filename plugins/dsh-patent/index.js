import { defineTool } from '@deepseek-ai/dsh-tools';
import { invoke } from './bridge.js';

export const name = 'arl-patent';
export const inject = ['tools'];

export function apply(ctx) {
  const active = new Set();
  const pending = new Set();
  ctx.effect(() => async () => {
    for (const controller of active) controller.abort();
    await Promise.allSettled([...pending]);
    active.clear();
  });
  ctx.tools.register(defineTool({
    name: 'arl_patent_review',
    description: 'Validate synthetic patent materials and return a traceable engineering disclosure draft. '
      + 'Optional search_json imports an existing candidate-bound public research record. '
      + 'Does not search the web, invoke models, approve patents or write files. '
      + 'BLOCKED is a domain outcome; do not repeatedly retry unchanged input.',
    parameters: {
      task_json: { type: 'string', required: true, description: 'Exact UTF-8 JSON candidate contents, not a path.' },
      policy: { type: 'string', description: 'direct (default) or strict; domain quality policy only.' },
      search_json: { type: 'string', description: 'Optional exact public search record JSON, not a path.' },
    },
    output: {
      schema: { type: 'object', additionalProperties: false, properties: {
        schema_version: { type: 'string', required: true },
        gate: { type: 'string', required: true },
        release_ready: { type: 'boolean', required: true },
        findings: { type: 'array', required: true, items: { type: 'object', properties: {}, additionalProperties: true } },
        artifacts: { type: 'object', required: true, properties: {}, additionalProperties: true },
        documents: { type: 'object', required: true, properties: {}, additionalProperties: true },
        execution_owner: { type: 'string', required: true },
        domain_policy: { type: 'string', required: true },
      } },
      render: (_args, value) => [{ type: 'text', text: JSON.stringify(value) }],
    },
    async execute(args, exec) {
      exec.signal.throwIfAborted();
      const controller = new AbortController();
      const cancel = () => controller.abort();
      exec.signal.addEventListener('abort', cancel, { once: true });
      active.add(controller);
      let work;
      try {
        if (exec.signal.aborted) controller.abort();
        work = invoke({ task_json: args.task_json, policy: args.policy ?? 'direct',
                              ...(args.search_json === undefined ? {} : { search_json: args.search_json }) }, controller.signal);
        pending.add(work);
        return await work;
      } finally {
        exec.signal.removeEventListener('abort', cancel);
        active.delete(controller);
        pending.delete(work);
      }
    },
  }));
}
