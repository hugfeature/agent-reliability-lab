import { spawn } from 'node:child_process';
import { fileURLToPath } from 'node:url';

const repo = fileURLToPath(new URL('../../', import.meta.url));
const MAX_INPUT = 4 * 1024 * 1024;
const MAX_OUTPUT = 8 * 1024 * 1024;

export function invoke(request, signal, python = 'python3') {
  signal?.throwIfAborted();
  const input = JSON.stringify(request);
  if (Buffer.byteLength(input) > MAX_INPUT) throw new Error('Patent input exceeds byte budget');
  return new Promise((resolve, reject) => {
    // Fixed executable arguments; no shell and no model-controlled paths or commands.
    const child = spawn(python, ['-m', 'arl.patent_capability'], {
      cwd: repo, stdio: ['pipe', 'pipe', 'ignore'], shell: false,
      env: { ...process.env, PYTHONPATH: repo, PYTHONNOUSERSITE: '1' },
    });
    let size = 0;
    const chunks = [];
    let failure;
    const abort = () => { failure = new Error('Patent tool cancelled'); child.kill('SIGKILL'); };
    signal?.addEventListener('abort', abort, { once: true });
    if (signal?.aborted) abort();
    child.stdin.on('error', () => {}); // early exit is reported from close/error
    child.on('error', () => { failure = new Error('Python capability could not start'); });
    child.stdout.on('data', (chunk) => {
      size += chunk.length;
      if (size > MAX_OUTPUT) { failure = new Error('Patent output exceeds byte budget'); child.kill('SIGKILL'); }
      else chunks.push(chunk);
    });
    child.on('close', (code) => {
      signal?.removeEventListener('abort', abort);
      if (failure) return reject(failure);
      if (code !== 0) return reject(new Error('Patent capability failed'));
      try { resolve(JSON.parse(Buffer.concat(chunks).toString('utf8'))); }
      catch { reject(new Error('Patent capability returned invalid JSON')); }
    });
    child.stdin.end(input);
  });
}
