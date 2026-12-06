const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');

const root = path.resolve(__dirname, '../..');
const html = fs.readFileSync(path.join(root, 'tara/web/index.html'), 'utf8');
const controller = fs.readFileSync(path.join(root, 'tara/web/video-projects.js'), 'utf8');

test('Video Studio always includes selectable subtitles in the MP4', () => {
  assert.match(html, /id="videoSubtitles"[^>]*checked[^>]*disabled/);
  assert.match(html, /Selectable subtitles \(always included\)/);
  assert.match(controller, /subtitles:\s*true/);
  assert.match(controller, /Selectable subtitle track embedded in MP4/);
  assert.match(controller, /Saved selectable track inside MP4/);
});
