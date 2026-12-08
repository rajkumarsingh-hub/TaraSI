/* Images and videos library controller for Tara Studio. */
(function exposeStudioLibrary(root, factory) {
  if (typeof module === 'object' && module.exports) module.exports = factory;
  root.TaraStudioLibrary = factory;
})(globalThis, function createStudioLibrary({ document, fetch, FormDataImpl = globalThis.FormData, notify = () => {}, promptImpl = (...args) => globalThis.prompt?.(...args), confirmImpl = (...args) => globalThis.confirm?.(...args) }) {
  const sections = {
    settings: ['videoSidebarStudio', 'videoSetupPanel'],
    images: ['studioSidebarImages', 'studioImagesContent'],
    videos: ['studioSidebarVideos', 'studioVideosContent'],
    characters: ['studioSidebarCharacters', 'studioCharactersContent'],
    bin: ['studioSidebarBin', 'studioBinContent'],
  };
  let activeSection = 'settings';

  async function responseJSON(response, fallback) {
    const body = await response.json();
    if (!response.ok) throw new Error(body.error || fallback);
    return body;
  }

  function imageNode(item) {
    const card = document.createElement('div'); card.className = 'studio-media-card';
    const button = document.createElement('button');
    button.type = 'button'; button.className = 'studio-media-tile studio-image-tile';
    button.title = `Open ${item.filename}`; button.setAttribute('aria-label', `Open image ${item.filename}`);
    const image = document.createElement('img');
    const applyImageOrientation = () => {
      if (!image.naturalWidth || !image.naturalHeight) return;
      const portrait = image.naturalHeight > image.naturalWidth;
      card.classList.add(portrait ? 'studio-media-portrait' : 'studio-media-landscape');
      button.style.setProperty('--media-ratio', `${image.naturalWidth} / ${image.naturalHeight}`);
    };
    image.addEventListener('load', applyImageOrientation);
    if (item.width && item.height) {
      const portrait = item.height > item.width;
      card.classList.add(portrait ? 'studio-media-portrait' : 'studio-media-landscape');
      button.style.setProperty('--media-ratio', `${item.width} / ${item.height}`);
    }
    image.src = item.thumbnail_url || item.url;
    image.alt = item.filename; image.loading = 'lazy'; button.append(image);
    if (image.complete) applyImageOrientation();
    const name = document.createElement('span'); name.className = 'studio-media-name'; name.textContent = item.filename; button.append(name);
    button.addEventListener('click', () => openOriginal(item));
    card.append(button, mediaActions(item));
    return card;
  }

  function videoNode(item) {
    const card = document.createElement('div'); card.className = `studio-media-card ${item.aspect_ratio === '9:16' ? 'studio-media-portrait' : 'studio-media-landscape'}`;
    const button = document.createElement('button');
    button.type = 'button'; button.className = 'studio-media-tile studio-video-tile';
    const portrait = item.aspect_ratio === '9:16';
    button.style.setProperty('--media-ratio', portrait ? '9 / 16' : '16 / 9');
    button.title = `Open ${item.filename}`; button.setAttribute('aria-label', `Open video ${item.filename}`);
    if (item.thumbnail_url) {
      const image = document.createElement('img'); image.src = item.thumbnail_url; image.alt = ''; image.loading = 'lazy'; button.append(image);
    } else {
      const placeholder = document.createElement('span'); placeholder.className = 'studio-video-placeholder'; placeholder.textContent = '▶'; button.append(placeholder);
    }
    const name = document.createElement('span'); name.className = 'studio-media-name'; name.textContent = item.filename; button.append(name);
    button.addEventListener('click', () => openOriginal(item));
    card.append(button, mediaActions(item));
    return card;
  }

  function actionButton(label, handler) {
    const button = document.createElement('button'); button.type = 'button'; button.textContent = label;
    button.addEventListener('click', event => { event.stopPropagation?.(); handler(button); });
    return button;
  }

  function mediaActions(item) {
    const menu = document.createElement('details'); menu.className = 'studio-card-menu';
    const trigger = document.createElement('summary'); trigger.textContent = '⋮'; trigger.title = 'More actions'; trigger.setAttribute('aria-label', `More actions for ${item.filename}`); menu.append(trigger);
    const actions = document.createElement('div'); actions.className = 'studio-media-actions';
    actions.append(actionButton('Rename', async () => {
      const filename = await promptImpl('New filename (keep the file extension):', item.filename);
      if (!filename || filename === item.filename) return;
      try { await responseJSON(await fetch(`/api/media/${item.id}/rename`, { method:'POST', headers:{'Content-Type':'application/json'}, body:JSON.stringify({filename}) }), 'Could not rename media.'); await load(item.kind); }
      catch (error) { notify(error.message); }
    }));
    const download = document.createElement('a'); download.textContent = 'Download'; download.href = `${item.url}?download=1`; download.download = item.filename; actions.append(download);
    actions.append(actionButton('Move to Bin', async () => {
      try { await responseJSON(await fetch(`/api/media/${item.id}/trash`, {method:'POST'}), 'Could not move media to the Temporary Bin.'); await load(item.kind); }
      catch (error) { notify(error.message); }
    }));
    menu.append(actions);
    menu.addEventListener('click', event => event.stopPropagation());
    return menu;
  }

  function binItem(item, type) {
    const row = document.createElement('div'); row.className = 'studio-bin-item';
    const label = document.createElement('div'); label.textContent = item.filename || item.name;
    const detail = document.createElement('small'); detail.textContent = `${type} · moved ${new Date((item.deleted_at || 0) * 1000).toLocaleString()}`; label.append(detail); row.append(label);
    const actions = document.createElement('div'); actions.className = 'studio-bin-actions';
    if (type === 'Character') {
      const download = document.createElement('button'); download.type = 'button'; download.textContent = 'Download JSON'; download.addEventListener('click', () => downloadCharacter(item)); actions.append(download);
      actions.append(actionButton('Restore', async () => { await binAction(`/api/video/characters/restore`, {id:item.id}, 'POST'); }));
      actions.append(actionButton('Delete permanently', async () => { if (await confirmImpl(`Permanently delete ${item.name}?`) !== true) return; await binAction(`/api/video/characters/bin/${item.id}`, null, 'DELETE'); }));
    } else {
      const download = document.createElement('a'); download.textContent = 'Download'; download.href = `${item.url}?download=1`; download.download = item.filename; actions.append(download);
      actions.append(actionButton('Restore', async () => { await binAction(`/api/media/${item.id}/restore`, null, 'POST'); }));
      actions.append(actionButton('Delete permanently', async () => { if (await confirmImpl(`Permanently delete ${item.filename}?`) !== true) return; await binAction(`/api/media/${item.id}`, null, 'DELETE'); }));
    }
    row.append(actions); return row;
  }

  function downloadCharacter(character) {
    const blob = new Blob([JSON.stringify(character, null, 2)], {type:'application/json'});
    const url = URL.createObjectURL(blob); const link = document.createElement('a'); link.href = url; link.download = `${String(character.name || 'character').replace(/[^a-z0-9_-]+/gi,'_')}.json`; link.click(); URL.revokeObjectURL(url);
  }

  // Retained for the legacy media-list fallback; the React cards build their viewer directly.
  function openOriginal(item) {
    const viewer = document.createElement('div'); viewer.className = 'studio-original-viewer';
    const media = document.createElement(item.kind === 'video' ? 'video' : 'img');
    media.src = item.url; media.className = 'studio-original-media';
    if (item.kind === 'video') { media.controls = true; media.playsInline = true; media.preload = 'metadata'; }
    else { media.alt = item.filename; media.addEventListener('click', event => event.stopPropagation()); }
    viewer.append(media);
    const close = document.createElement('button'); close.type = 'button'; close.className = 'studio-original-close'; close.textContent = 'Close';
    close.setAttribute('aria-label', 'Close full-size media');
    close.addEventListener('click', () => document.dispatchEvent(new CustomEvent('tara:media-lightbox-close')));
    viewer.append(close);
    document.dispatchEvent(new CustomEvent('tara:media-lightbox-open', { detail: { content: viewer } }));
  }

  async function binAction(url, body, method) {
    try { await responseJSON(await fetch(url, {method, ...(body ? {headers:{'Content-Type':'application/json'},body:JSON.stringify(body)} : {})}), 'Could not update Temporary Bin.'); await loadBin(); }
    catch (error) { notify(error.message); }
  }

  async function loadBin() {
    const [media, characterResponse] = await Promise.all([
      responseJSON(await fetch('/api/media?kind=bin', {cache:'no-store'}), 'Could not load Temporary Bin.'),
      responseJSON(await fetch('/api/video/characters/bin', {cache:'no-store'}), 'Could not load deleted characters.'),
    ]);
    const items = [...(media.items || []).map(item => ({...item, _type:item.kind === 'image' ? 'Image' : 'Video'})), ...(characterResponse.characters || []).map(item => ({...item,_type:'Character'}))];
    const list = document.getElementById('studioBinItems');
    list.dataset.items = JSON.stringify(items);
    list.dispatchEvent(new CustomEvent('tara:studio-bin-update', { detail: { items } }));
    return items;
  }

  function renderGroup(container, entries, kind, source) {
    container.dataset.items = JSON.stringify(entries);
    container.dispatchEvent(new CustomEvent('tara:studio-media-group-update', { detail: { items: entries } }));
  }

  async function load(kind) {
    const result = await responseJSON(await fetch(`/api/media?kind=${kind}`, { cache: 'no-store' }), `Could not load ${kind}s.`);
    renderGroup(document.getElementById(kind === 'image' ? 'studioImagesUploaded' : 'studioVideosUploaded'), result.uploaded || [], kind, 'uploaded');
    renderGroup(document.getElementById(kind === 'image' ? 'studioImagesGenerated' : 'studioVideosGenerated'), result.generated || [], kind, 'generated');
    return result;
  }

  async function upload(kind, files) {
    const list = Array.from(files || []);
    if (!list.length) return [];
    const records = [];
    for (const file of list) {
      const form = new FormDataImpl(); form.append('file', file, file.name);
      const result = await responseJSON(await fetch('/api/media/upload', { method: 'POST', body: form }), `Could not upload ${file.name}.`);
      records.push(result.media);
    }
    await load(kind);
    notify(`${records.length} ${kind === 'image' ? 'image' : 'video'}${records.length === 1 ? '' : 's'} uploaded.`);
    return records;
  }

  function show(section) {
    if (!sections[section]) return Promise.resolve(null);
    activeSection = section;
    const reactOwned = document.getElementById('videoSidebarContent')?.dataset.reactSidebar === 'true';
    if (!reactOwned) {
      for (const [name, [navId, panelId]] of Object.entries(sections)) {
        document.getElementById(navId).setAttribute('aria-current', name === section ? 'page' : 'false');
        if (name !== 'settings') document.getElementById(panelId).hidden = name !== section;
      }
      globalThis.videoProjectController?.setPane?.(section === 'settings' ? 'setup' : 'library');
      document.getElementById('videoSidebarStudio').setAttribute('aria-expanded', 'true');
    }
    if (section === 'images' || section === 'videos') {
      if (!reactOwned) return load(section === 'images' ? 'image' : 'video').catch(error => { notify(error.message); throw error; });
      return Promise.resolve(null);
    }
    if (section === 'characters') return reactOwned ? Promise.resolve(null) : globalThis.videoProjectController?.showCharacterGallery?.() || Promise.resolve(null);
    if (section === 'bin' && !reactOwned) return loadBin().catch(error => { notify(error.message); throw error; });
    if (section === 'bin') return Promise.resolve(null);
    return Promise.resolve(null);
  }

  function bind() {
    document.addEventListener('tara:open-video-studio', event => {
      if (event.detail?.view === 'library') show(event.detail.section).catch(() => {});
      else if (event.detail?.view === 'settings' && document.getElementById('videoSidebarContent')?.dataset.reactSidebar !== 'true') show('settings').catch(() => {});
    });
  }

  return { bind, show, load, upload, openOriginal, renderGroup, get activeSection() { return activeSection; } };
});
