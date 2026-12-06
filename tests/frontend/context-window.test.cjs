const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');

const html = fs.readFileSync(path.resolve(__dirname, '../../tara/web/index.html'), 'utf8');

test('context choices reload from the active model metadata', () => {
  assert.match(html, /function renderContextWindowSettings\(data\)/);
  assert.match(html, /data\.context_window_options/);
  assert.match(html, /data\.context_window_model_limit/);
  assert.match(html, /renderContextWindowSettings\(data\)/);
  assert.match(html, /contextWindowModelSupport/);
});
