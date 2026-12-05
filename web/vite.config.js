import { readdirSync } from 'node:fs';
import { fileURLToPath } from 'node:url';
import { defineConfig } from 'vite';

const webRoot = new URL('./', import.meta.url);
const pages = readdirSync(webRoot, { withFileTypes: true })
  .filter(entry => entry.isFile() && entry.name.endsWith('.html'))
  .map(entry => fileURLToPath(new URL(entry.name, webRoot)));

export default defineConfig({ build: { rolldownOptions: { input: pages } } });
