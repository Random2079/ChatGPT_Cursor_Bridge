#!/usr/bin/env node
/**
 * Build guard: mini.html must not load the large app CSS; index.html must not
 * load the Astra mini stylesheet. Prevents the shared-entry CSS bleed regression.
 */
import {readFileSync, readdirSync, existsSync} from 'node:fs';
import {join, dirname} from 'node:path';
import {fileURLToPath} from 'node:url';

const root = join(dirname(fileURLToPath(import.meta.url)), '..');
const dist = join(root, 'dist');

function fail(msg) {
  console.error(`CSS isolation check FAILED: ${msg}`);
  process.exit(1);
}

if (!existsSync(dist)) fail('dist/ missing — run vite build first');

const miniHtml = readFileSync(join(dist, 'mini.html'), 'utf8');
const indexHtml = readFileSync(join(dist, 'index.html'), 'utf8');

const cssLinks = (html) => [...html.matchAll(/href="([^"]+\.css)"/g)].map((m) => m[1]);
const miniCss = cssLinks(miniHtml);
const indexCss = cssLinks(indexHtml);

if (!miniCss.length) fail('mini.html has no CSS link');
if (!indexCss.length) fail('index.html has no CSS link');

const assets = readdirSync(join(dist, 'assets'));
const miniCssFiles = assets.filter((f) => f.startsWith('mini-') && f.endsWith('.css'));
const mainCssFiles = assets.filter((f) => (f.startsWith('main-') || f.startsWith('index-') || f.startsWith('style')) && f.endsWith('.css'));

for (const href of miniCss) {
  const base = href.split('/').pop();
  if (!base.startsWith('mini-')) fail(`mini.html loads non-mini CSS: ${href}`);
  const text = readFileSync(join(dist, 'assets', base), 'utf8');
  if (text.includes('--sidebar:') || text.includes('.layout{') || text.includes('aside.open')) {
    fail(`mini CSS still contains large-app rules (${base})`);
  }
  if (!text.includes('--a-bg') || !text.includes('.mini-astra')) {
    fail(`mini CSS missing Astra tokens (${base})`);
  }
}

for (const href of indexCss) {
  const base = href.split('/').pop();
  if (base.startsWith('mini-')) fail(`index.html loads Astra mini CSS: ${href}`);
  const text = readFileSync(join(dist, 'assets', base), 'utf8');
  if (text.includes('--a-bg:') && text.includes('.transfer-mini.mini-astra')) {
    fail(`app CSS still contains Astra mini rules (${base})`);
  }
}

if (!miniCssFiles.length) fail('no mini-*.css asset emitted');
console.log('CSS isolation OK', {miniCss, indexCss, miniCssFiles, mainCssFiles: mainCssFiles.slice(0, 3)});
