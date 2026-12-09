const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const createStudioLibrary = require('../../tara/web/studio-library.js');

class Node {
  constructor(tag = 'div', id = '') {
    this.tagName = tag.toUpperCase(); this.id = id; this.children = []; this.dataset = {};
    this.attributes = {}; this.listeners = {}; this.hidden = false; this.value = ''; this.files = [];
  }
  addEventListener(type, fn) { (this.listeners[type] ||= []).push(fn); }
  setAttribute(name, value) { this.attributes[name] = value; }
  append(...items) { this.children.push(...items); }
  dispatchEvent(event) {
    for (const fn of this.listeners[event.type] || []) fn(event);
    return true;
  }
}

const ids = [
  'videoSidebarContent', 'videoSidebarStudio', 'videoSetupPanel', 'studioLibraryPanel',
  'studioSidebarImages', 'studioSidebarVideos', 'studioSidebarCharacters', 'studioSidebarBin',
  'studioImagesContent', 'studioVideosContent', 'studioCharactersContent', 'studioBinContent',
  'studioImagesUploaded', 'studioImagesGenerated', 'studioVideosUploaded', 'studioVideosGenerated', 'studioBinItems',
];

function fixture({ fetchImpl, notify = () => {}, showCharacterGallery = async () => {} } = {}) {
  const nodes = Object.fromEntries(ids.map(id => [id, new Node('div', id)]));
  const documentListeners = {};
  const document = {
    getElementById: id => nodes[id] || null,
    createElement: tag => new Node(tag),
    addEventListener: (type, fn) => (documentListeners[type] ||= []).push(fn),
    dispatchEvent(event) {
      for (const fn of documentListeners[event.type] || []) fn(event);
      return true;
    },
  };
  const requests = [];
  const fetch = fetchImpl || (async (url, options = {}) => {
    requests.push({ url, options });
    if (url === '/api/media/upload') return { ok: true, json: async () => ({ media: { filename: options.body.items[0][1].name } }) };
    if (url === '/api/media?kind=bin') return { ok: true, json: async () => ({ items: [] }) };
    if (url === '/api/video/characters/bin') return { ok: true, json: async () => ({ characters: [] }) };
    return { ok: true, json: async () => ({ uploaded: [], generated: [] }) };
  });
  class FormDataFake { constructor() { this.items = []; } append(...args) { this.items.push(args); } }
  const ui = createStudioLibrary({ document, fetch, FormDataImpl: FormDataFake, notify });
  global.videoProjectController = { setPane() {}, showCharacterGallery };
  return { ui, nodes, document, requests };
}

test('fallback markup keeps navigation and React mount points', () => {
  const html = fs.readFileSync(path.join(__dirname, '../../tara/web/index.html'), 'utf8');
  for (const id of ['studioSidebarImages', 'studioSidebarVideos', 'studioSidebarCharacters', 'studioSidebarBin',
    'studioImagesUploaded', 'studioImagesGenerated', 'studioVideosUploaded', 'studioVideosGenerated',
    'videoCharacterList', 'studioBinItems', 'mediaLightboxMount']) assert.match(html, new RegExp(`id="${id}"`));
  assert.match(html, /src="\/studio-library\.js"/);
});

test('fallback navigation updates selection, fetches media, and publishes both groups', async () => {
  const uploaded = [{ id: 'm1', filename: 'one.png', kind: 'image' }];
  const generated = [{ id: 'm2', filename: 'made.png', kind: 'image' }];
  const { ui, nodes, requests } = fixture({ fetchImpl: async url => {
    requests.push({ url });
    return { ok: true, json: async () => ({ uploaded, generated }) };
  } });
  const events = [];
  for (const id of ['studioImagesUploaded', 'studioImagesGenerated']) nodes[id].addEventListener('tara:studio-media-group-update', e => events.push(e.detail.items));
  await ui.show('images');
  assert.equal(ui.activeSection, 'images');
  assert.equal(nodes.studioSidebarImages.attributes['aria-current'], 'page');
  assert.equal(nodes.studioSidebarVideos.attributes['aria-current'], 'false');
  assert.equal(requests[0].url, '/api/media?kind=image');
  assert.deepEqual(events, [uploaded, generated]);
  assert.deepEqual(JSON.parse(nodes.studioImagesUploaded.dataset.items), uploaded);
  assert.equal(await ui.show('unknown'), null);
});

test('bound library navigation reaches the fallback controller for video and characters', async () => {
  const calls = [];
  const { ui, document } = fixture({ showCharacterGallery: async () => calls.push('characters'), fetchImpl: async url => {
    calls.push(url); return { ok: true, json: async () => ({ uploaded: [], generated: [] }) };
  } });
  ui.bind();
  document.dispatchEvent(new CustomEvent('tara:open-video-studio', { detail: { view: 'library', section: 'videos' } }));
  await new Promise(resolve => setImmediate(resolve));
  document.dispatchEvent(new CustomEvent('tara:open-video-studio', { detail: { view: 'library', section: 'characters' } }));
  await new Promise(resolve => setImmediate(resolve));
  assert.deepEqual(calls, ['/api/media?kind=video', 'characters']);
});

test('uploads submit each file, refresh the media group, and report completion', async () => {
  const requests = [];
  const messages = [];
  const { ui } = fixture({ notify: message => messages.push(message), fetchImpl: async (url, options = {}) => {
    requests.push({ url, options });
    if (url === '/api/media/upload') return { ok: true, json: async () => ({ media: { filename: options.body.items[0][1].name } }) };
    return { ok: true, json: async () => ({ uploaded: [], generated: [] }) };
  } });
  const records = await ui.upload('image', [{ name: 'a.png' }, { name: 'b.png' }]);
  assert.deepEqual(records.map(item => item.filename), ['a.png', 'b.png']);
  assert.deepEqual(requests.filter(r => r.url === '/api/media/upload').map(r => r.options.body.items[0][1].name), ['a.png', 'b.png']);
  assert.ok(requests.some(r => r.url === '/api/media?kind=image'));
  assert.ok(messages.includes('2 images uploaded.'));
});

test('media actions expose the lightbox bridge and Bin publishes media and character records', async () => {
  const { ui, nodes, document } = fixture({ fetchImpl: async url => ({ ok: true, json: async () =>
    url === '/api/media?kind=bin'
      ? { items: [{ id: 'm1', kind: 'image', filename: 'deleted.png' }] }
      : url === '/api/video/characters/bin'
        ? { characters: [{ id: 'c1', name: 'Mina' }] }
        : { uploaded: [], generated: [] },
  }) });
  const events = [];
  document.addEventListener('tara:media-lightbox-open', event => events.push(event));
  document.addEventListener('tara:media-lightbox-close', event => events.push(event));
  ui.openOriginal({ kind: 'image', filename: 'photo.png', url: '/original/photo.png' });
  const viewer = events[0].detail.content;
  assert.equal(events[0].type, 'tara:media-lightbox-open');
  assert.equal(viewer.children[0].src, '/original/photo.png');
  viewer.children[1].dispatchEvent(new CustomEvent('click'));
  assert.equal(events[1].type, 'tara:media-lightbox-close');

  let binUpdate;
  nodes.studioBinItems.addEventListener('tara:studio-bin-update', event => { binUpdate = event.detail.items; });
  await ui.show('bin');
  assert.deepEqual(binUpdate.map(item => item._type), ['Image', 'Character']);
  assert.deepEqual(JSON.parse(nodes.studioBinItems.dataset.items), binUpdate);
});
