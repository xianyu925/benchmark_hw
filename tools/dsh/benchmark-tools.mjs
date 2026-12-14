import { readFile, realpath } from 'node:fs/promises';
import { resolve, relative, isAbsolute, extname } from 'node:path';
import { defineTool } from '@deepseek-ai/dsh-tools';

export const name = 'verifyflow-tools';
export const inject = ['tools'];

export function serviceURL(base, path = '/') {
  const root = new URL(base);
  if (root.protocol !== 'http:' || root.hostname !== '127.0.0.1') throw Error('Expected the benchmark loopback service');
  const url = new URL(path, root);
  if (url.origin !== root.origin || url.protocol !== 'http:') throw Error('Only this task service is allowed');
  return url.href;
}

export async function containedFile(workspace, path) {
  const root = await realpath(workspace);
  const actual = await realpath(resolve(root, path));
  const rel = relative(root, actual);
  if (rel.startsWith('..') || isAbsolute(rel)) throw Error('Input must be inside the task workspace');
  if (!['.md', '.txt'].includes(extname(actual).toLowerCase())) throw Error('Only task documentation is readable through this tool');
  return actual;
}

export function apply(ctx, config) {
  const allowed = new Set();
  const register = (name, description, parameters, execute) => {
    allowed.add(name);
    ctx.tools.register(defineTool({name, description, parameters,
      output: {schema: {type: 'string'}, render: (_args, value) => [{type: 'text', text: value}]},
      async execute(args, exec) { return JSON.stringify(await execute(args, exec)); }
    }));
  };
  const string = description => ({type: 'string', required: true, description});
  register('read_task_document', 'Read a supplied Markdown or text document inside this task workspace.',
    {path: string('Relative document path, for example API.md')},
    async ({path}) => readFile(await containedFile(config.workspace, path), 'utf8'));

  if (config.profile === 'api_only') {
    register('api_request', 'Call the task business API. Only this run\'s local service is accessible. HTTP error status is returned as data.',
      {method: string('GET or POST'), path: string('API path including query parameters'),
        body: {type: 'string', description: 'JSON body for POST; omit for GET'}},
      async ({method, path, body}, exec) => {
        if (!['GET', 'POST'].includes(method)) throw Error('Only GET and POST are available');
        const response = await fetch(serviceURL(config.baseURL, path), {method, redirect: 'manual',
          headers: {'Content-Type': 'application/json'},
          ...(method === 'POST' && body ? {body: JSON.stringify(JSON.parse(body))} : {}),
          signal: AbortSignal.any([exec.signal, AbortSignal.timeout(30000)])});
        const text = await response.text();
        let payload;
        try {payload = JSON.parse(text);} catch {payload = text;}
        return {status: response.status, body: payload};
      });
  } else if (config.profile === 'browser_only') {
    let browser, page;
    const getPage = async () => {
      if (!page) {
        const {chromium} = await import('playwright-core');
        browser = await chromium.launch({headless: true, channel: config.browserChannel || 'msedge'});
        const context = await browser.newContext({acceptDownloads: false, serviceWorkers: 'block'});
        await context.route('**/*', route => {
          try {
            serviceURL(config.baseURL, route.request().url());
            return route.continue();
          } catch {return route.abort();}
        });
        page = await context.newPage();
        page.setDefaultTimeout(10000);
        await page.goto(serviceURL(config.baseURL), {waitUntil: 'networkidle'});
      }
      return page;
    };
    const snapshot = async () => {
      const current = await getPage();
      return {url: current.url(), title: await current.title(), text: await current.locator('body').innerText(),
        controls: await current.locator('input,select,button').evaluateAll(nodes => nodes.map((n, index) => ({
          tag: n.tagName.toLowerCase(), type: n.type, id: n.id, label: n.getAttribute('aria-label'),
          text: n.tagName === 'BUTTON' ? n.textContent : undefined, value: n.value, checked: n.checked,
          disabled: n.disabled, selector: n.id ? '#' + n.id : n.getAttribute('aria-label') ?
            '[aria-label=' + JSON.stringify(n.getAttribute('aria-label')) + ']' : null,
          options: n.tagName === 'SELECT' ? [...n.options].map(o => ({value:o.value,text:o.text})) : undefined
        })))};
    };
    register('browser_snapshot', 'Inspect the current rendered webpage and its controls through a real browser.', {}, snapshot);
    register('browser_navigate', 'Navigate within this task\'s local website.', {path: string('Local path, for example /')},
      async ({path}) => {await (await getPage()).goto(serviceURL(config.baseURL, path)); return snapshot();});
    register('browser_click', 'Click a webpage control by a CSS selector from the snapshot.', {selector: string('CSS selector')},
      async ({selector}) => {await (await getPage()).locator(selector).click(); await page.waitForTimeout(150); return snapshot();});
    register('browser_fill', 'Fill a webpage input.', {selector: string('CSS selector'), value: string('Input value')},
      async ({selector, value}) => {await (await getPage()).locator(selector).fill(value); return snapshot();});
    register('browser_select', 'Select a dropdown option.', {selector: string('CSS selector'), value: string('Option value')},
      async ({selector, value}) => {await (await getPage()).locator(selector).selectOption(value); return snapshot();});
    let closing;
    const close = () => closing ??= (async () => {
      if (page) await page.screenshot({path: resolve(config.traceDir, 'browser-final.png'), fullPage: true, timeout: 5000}).catch(() => {});
      if (browser) await browser.close();
    })();
    // Headless waits for active handles before process shutdown. Release the browser
    // when the turn ends, rather than waiting for application disposal to begin.
    ctx.on('session/event', (_session, event) => {if (event.type === 'turn/end') void close();});
    ctx.on('dispose', close);
  } else {
    throw Error('Unsupported benchmark tool profile');
  }
  // The guard also rejects any tool introduced by another profile plugin.
  ctx.tools.guard(exec => allowed.has(exec.definition.name) ? undefined : 'This task only permits its benchmark browser/API tools');
}
