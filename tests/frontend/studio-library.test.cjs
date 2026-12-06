const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const createStudioLibrary = require('../../tara/web/studio-library.js');

class Node {
  constructor(tag = 'div', id = '') {
    this.tagName = tag.toUpperCase(); this.id = id; this.children = []; this.dataset = {}; this.style = { setProperty: (name, value) => { this.style[name] = value; } }; this._className = '';
    this.attributes = {}; this.listeners = {}; this.classNames = new Set(); this.classList = {
      add: name => this.classNames.add(name), remove: name => this.classNames.delete(name),
      contains: name => this.classNames.has(name),
      toggle: (name, force) => { const shouldAdd = force ?? !this.classNames.has(name); if (shouldAdd) this.classNames.add(name); else this.classNames.delete(name); return shouldAdd; },
    };
    this.hidden = false; this.value = ''; this.files = []; this.textContent = ''; this.clicked = 0;
  }
  set className(value) { this._className = value; this.classNames = new Set(String(value).split(/\s+/).filter(Boolean)); }
  get className() { return this._className; }
  addEventListener(type, handler) { this.listeners[type] = handler; }
  setAttribute(name, value) { this.attributes[name] = value; }
  append(...nodes) { this.children.push(...nodes); }
  replaceChildren(...nodes) { this.children = nodes; }
  click() { this.clicked++; this.listeners.click?.({ currentTarget: this, target: this }); }
  async fire(type, event = {}) { event.currentTarget ||= this; event.target ||= this; return this.listeners[type]?.(event); }
}

const ids = ['videoSidebarStudio','studioSidebarImages','studioSidebarVideos','studioSidebarCharacters','studioSidebarBin',
  'videoSetupPanel','studioLibraryPanel','studioImagesContent','studioVideosContent','studioCharactersContent','studioBinContent','studioBinItems','studioBinEmpty','videoCharacterDetailsContent','videoCharacterFormContent',
  'studioImagesUploaded','studioImagesGenerated','studioVideosUploaded','studioVideosGenerated',
  'studioImageUpload','studioVideoUpload','mediaLightbox'];

function fixture({ fetchImpl, notify, promptImpl, confirmImpl } = {}) {
  const nodes = Object.fromEntries(ids.map(id => [id, new Node(id.includes('Upload') ? 'input' : 'div', id)]));
  const listeners = {};
  const document = {
    getElementById: id => { if (!nodes[id]) throw new Error(`Missing node ${id}`); return nodes[id]; },
    createElement: tag => new Node(tag),
    addEventListener: (type, fn) => { listeners[type] = fn; },
  };
  const requests = [];
  const defaultFetch = async (url, options = {}) => {
    requests.push({ url, options });
    if (url === '/api/media/upload') return { ok: true, json: async () => ({ media: { filename: options.body.items[0][1].name } }) };
    const kind = url.includes('kind=video') ? 'video' : 'image';
    return { ok: true, json: async () => ({ uploaded: [], generated: [] }) };
  };
  const messages = [];
  class FormDataFake { constructor() { this.items = []; } append(...args) { this.items.push(args); } }
  const ui = createStudioLibrary({ document, fetch: fetchImpl || defaultFetch, FormDataImpl: FormDataFake, notify: notify || (message => messages.push(message)), promptImpl: promptImpl || (() => null), confirmImpl: confirmImpl || (() => false) });
  global.videoProjectController = { setPane: name => { nodes.videoSetupPanel.hidden = name !== 'setup'; nodes.studioLibraryPanel.hidden = name !== 'library'; }, loadVideoCharacters: async () => {} };
  return { ui, nodes, listeners, requests, messages };
}

test('studio settings markup includes all three library submenus and character sections', () => {
  const html = fs.readFileSync(path.join(__dirname, '../../tara/web/index.html'), 'utf8');
  for (const id of ['studioSidebarImages','studioSidebarVideos','studioSidebarCharacters','studioSidebarBin','studioImageUpload','studioVideoUpload','videoCharacterVoiceName','videoCharacterImageGuidance','videoCharacterAspect']) assert.match(html, new RegExp(`id="${id}"`));
  assert.match(html, /src="\/studio-library\.js"/);
  assert.match(html, /id="studioSidebarSubmenu" aria-label="Studio Settings"/);
  assert.match(html, /id="studioLibraryPanel" hidden/);
  assert.match(html, /id="videoCharacterAdd"[^>]*>.*Add Character/s);
  assert.match(html, /id="videoCharacterDetailsContent" hidden/);
  assert.match(html, /id="videoCharacterFormContent" hidden/);
  assert.match(html, /id="videoCharacterEdit"/);
  assert.match(html, /id="videoCharacterDownload"/);
  assert.match(html, /Move to Temporary Bin/);
  assert.match(html, /id="studioBinContent" hidden/);
  assert.doesNotMatch(html, /studio-submenu/);
  assert.match(html, /\.studio-media-tile img\s*\{[^}]*object-fit:\s*contain/);
  assert.match(html, /\.studio-media-tile img\s*\{[^}]*width:\s*100%/);
  assert.match(html, /\.studio-media-card\.studio-media-portrait\s*\{[^}]*align-self:flex-start/);
  assert.match(html, /\.studio-media-card\.studio-media-landscape\s*\{[^}]*align-self:flex-end/);
  assert.match(html, /\.studio-gallery-grid\s*\{[^}]*display:flex/);
  assert.match(html, /\.studio-upload-tile\s*\{[^}]*flex:0 0 calc\(\(100% - 30px\)\/4\); aspect-ratio:9\/16/);
  assert.match(html, /\.studio-media-card\.studio-media-portrait\s*\{[^}]*flex:0 0 calc\(\(100% - 30px\)\/4\)/);
  assert.match(html, /\.studio-character-card img[^}]*object-fit:\s*contain/);
});

test('show switches the active submenu and loads its uploaded and generated groups', async () => {
  const { ui, nodes, requests } = fixture();
  await ui.show('images');
  assert.equal(ui.activeSection, 'images');
  assert.equal(nodes.studioSidebarImages.attributes['aria-current'], 'page');
  assert.equal(nodes.studioSidebarVideos.attributes['aria-current'], 'false');
  assert.equal(nodes.videoSetupPanel.hidden, true);
  assert.equal(nodes.studioLibraryPanel.hidden, false);
  assert.equal(nodes.studioImagesContent.hidden, false);
  assert.equal(requests[0].url, '/api/media?kind=image');
  await ui.show('videos');
  assert.equal(requests[1].url, '/api/media?kind=video');
  assert.equal(nodes.studioSidebarVideos.attributes['aria-current'], 'page');
  assert.equal(await ui.show('unknown'), null);
});

test('uploaded and generated image groups keep insertion order and open the original image', async () => {
  const uploaded = ['one.png','two.png'].map(filename => ({ filename, kind: 'image', width:100, height:200, url: `/original/${filename}`, thumbnail_url: `/thumb/${filename}` }));
  const { ui, nodes } = fixture({ fetchImpl: async () => ({ ok: true, json: async () => ({ uploaded, generated: [{ ...uploaded[0], filename: 'made.png' }] }) }) });
  await ui.load('image');
  const cards = nodes.studioImagesUploaded.children.filter(item => item.classNames.has('studio-media-portrait'));
  assert.equal(cards.length, 2);
  assert.equal(cards[0].children[0].children[0].src, '/thumb/one.png');
  assert.equal(cards[1].children[0].children.at(-1).textContent, 'two.png');
  assert.equal(nodes.studioImagesGenerated.children.filter(item => item.classNames.has('studio-media-portrait')).length, 1);
  cards[0].children[0].click();
  assert.equal(nodes.mediaLightbox.classList.contains('hidden'), false);
  assert.equal(nodes.mediaLightbox.children[0].children[0].tagName, 'IMG');
  assert.equal(nodes.mediaLightbox.children[0].children[0].src, '/original/one.png');
  const close = nodes.mediaLightbox.children[0].children[1];
  close.click();
  assert.equal(nodes.mediaLightbox.classList.contains('hidden'), true);
});

test('video tiles keep the supplied portrait or landscape ratio and open a full-size player', async () => {
  const videos = [
    { filename: 'portrait.mp4', kind: 'video', aspect_ratio: '9:16', url: '/original/p.mp4', thumbnail_url: '/thumb/p.jpg' },
    { filename: 'wide.mp4', kind: 'video', aspect_ratio: '16:9', url: '/original/w.mp4' },
  ];
  const { ui, nodes } = fixture({ fetchImpl: async () => ({ ok: true, json: async () => ({ uploaded: videos, generated: [] }) }) });
  await ui.load('video');
  const cards = nodes.studioVideosUploaded.children.filter(item => item.classNames.has('studio-media-portrait') || item.classNames.has('studio-media-landscape'));
  assert.equal(cards[0].children[0].style['--media-ratio'], '9 / 16');
  assert.equal(cards[0].classList.contains('studio-media-portrait'), true);
  assert.equal(cards[0].children[0].children[0].src, '/thumb/p.jpg');
  assert.equal(cards[1].children[0].style['--media-ratio'], '16 / 9');
  assert.equal(cards[1].classList.contains('studio-media-landscape'), true);
  assert.equal(cards[1].children[0].children[0].textContent, '▶');
  cards[0].children[0].click();
  const player = nodes.mediaLightbox.children[0].children[0];
  assert.equal(player.tagName, 'VIDEO');
  assert.equal(player.src, '/original/p.mp4');
  assert.equal(player.controls, true);
});

test('Temporary Bin lists media and characters and restores media', async () => {
  const requests = [];
  const { ui, nodes } = fixture({ confirmImpl:()=>true, fetchImpl: async (url, options = {}) => {
    requests.push([url, options.method || 'GET']);
    if (url === '/api/media?kind=bin') return {ok:true,json:async()=>({items:[{id:'a'.repeat(32),kind:'image',filename:'saved.png',url:'/file',deleted_at:1}]})};
    if (url === '/api/video/characters/bin') return {ok:true,json:async()=>({characters:[{id:'c1',name:'Mina',deleted_at:2}]})};
    return {ok:true,json:async()=>({media:{}})};
  } });
  await ui.show('bin');
  assert.equal(ui.activeSection,'bin');
  assert.equal(nodes.studioBinContent.hidden,false);
  assert.equal(nodes.studioBinItems.children.length,2);
  assert.equal(nodes.studioBinEmpty.hidden,true);
  await nodes.studioBinItems.children[0].children[1].children[1].click();
  assert.ok(requests.some(([url,method])=>url==='/api/media/aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa/restore'&&method==='POST'));
  const characterActions=nodes.studioBinItems.children[1].children[1];
  assert.equal(characterActions.children[0].textContent,'Download JSON');
  await characterActions.children[1].click();
  await characterActions.children[2].click();
  assert.ok(requests.some(([url,method])=>url==='/api/video/characters/restore'&&method==='POST'));
  assert.ok(requests.some(([url,method])=>url==='/api/video/characters/bin/c1'&&method==='DELETE'));
});

test('Media cards expose rename, download, and recoverable move actions', async () => {
  const requests=[];
  const item={id:'b'.repeat(32),filename:'old.png',kind:'image',width:100,height:200,url:'/media/full',thumbnail_url:'/media/thumb'};
  const {ui,nodes}=fixture({promptImpl:()=> 'new.png', fetchImpl:async(url,options={})=>{
    requests.push([url,options.method||'GET']);
    if(url==='/api/media?kind=image') return {ok:true,json:async()=>({uploaded:[item],generated:[]})};
    return {ok:true,json:async()=>({media:{}})};
  }});
  await ui.load('image');
  const card=nodes.studioImagesUploaded.children.find(node=>node.classNames.has('studio-media-portrait'));
  const menu=card.children[1];
  assert.equal(menu.children[0].textContent,'⋮');
  const actions=menu.children[1];
  assert.equal(actions.children[1].href,'/media/full?download=1');
  await actions.children[0].click();
  await actions.children[2].click();
  assert.ok(requests.some(([url,method])=>url===`/api/media/${item.id}/rename`&&method==='POST'));
  assert.ok(requests.some(([url,method])=>url===`/api/media/${item.id}/trash`&&method==='POST'));
});

test('blank upload tiles open pickers and multiple files upload sequentially', async () => {
  const files = [{ name: 'a.png' }, { name: 'b.png' }];
  const { ui, nodes, requests, messages } = fixture();
  await ui.show('images');
  nodes.studioImagesUploaded.children[0].click();
  assert.equal(nodes.studioImageUpload.clicked, 1);
  const records = await ui.upload('image', files);
  assert.deepEqual(records.map(item => item.filename), files.map(item => item.name));
  const uploads = requests.filter(item => item.url === '/api/media/upload');
  assert.deepEqual(uploads.map(item => item.options.body.items[0][1].name), ['a.png','b.png']);
  assert.ok(messages.some(message => message.includes('2 images uploaded')));
});

test('upload selection is cleared after upload errors and errors are reported', async () => {
  const { ui, nodes, messages } = fixture({ fetchImpl: async () => ({ ok: false, json: async () => ({ error: 'Unsupported file.' }) }) });
  ui.bind();
  nodes.studioImageUpload.files = [{ name: 'bad.svg' }];
  await nodes.studioImageUpload.fire('change');
  assert.equal(nodes.studioImageUpload.value, '');
  assert.ok(messages.includes('Unsupported file.'));
});

test('library fetch errors are surfaced and characters refresh the video character list', async () => {
  const { ui, nodes } = fixture({ fetchImpl: async () => ({ ok: false, json: async () => ({ error: 'Offline' }) }) });
  await assert.rejects(ui.load('image'), /Offline/);
  let refreshed = false;
  global.videoProjectController = { loadVideoCharacters: async () => { refreshed = true; } };
  await ui.show('characters');
  delete global.videoProjectController;
  assert.equal(refreshed, true);
  assert.equal(nodes.studioCharactersContent.hidden, false);
});

test('studio settings event returns to Local Setup and backdrop closes viewer', async () => {
  const { ui, nodes, listeners } = fixture();
  ui.bind();
  await listeners['tara:open-video-studio']({ detail: { view: 'settings' } });
  assert.equal(ui.activeSection, 'settings');
  assert.equal(nodes.videoSetupPanel.hidden, false);
  assert.equal(nodes.studioLibraryPanel.hidden, true);
  let prevented = false;
  await nodes.mediaLightbox.fire('click', { target: { id: 'mediaLightbox' }, currentTarget: nodes.mediaLightbox });
  assert.equal(nodes.mediaLightbox.classList.contains('hidden'), true);
  assert.equal(prevented, false);
});
