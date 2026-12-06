const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const createVideoProjectsUI = require('../../tara/web/video-projects.js');

class FakeNode {
  constructor(tag = 'div') {
    this.tag = tag;
    this.children = [];
    this.dataset = {};
    this.attributes = {};
    this.listeners = {};
    this.classNames = new Set();
    this.classList = { add: name => this.classNames.add(name), remove: name => this.classNames.delete(name) };
    this.textContent = '';
    this.value = '';
    this.checked = false;
    this.disabled = false;
    this.scrollTop = 0;
    this.firstChild = { textContent: '' };
  }
  get firstElementChild() { return this.children[0] || null; }
  addEventListener(type, handler) { this.listeners[type] = handler; }
  setAttribute(name, value) { this.attributes[name] = value; }
  removeAttribute(name) { delete this.attributes[name]; }
  append(...nodes) { this.children.push(...nodes); }
  prepend(...nodes) { this.children.unshift(...nodes); }
  replaceChildren(...nodes) { this.children = nodes; }
  showModal() { this.open = true; }
  close() { this.open = false; }
  querySelector() { return this.submitButton; }
  async fire(type, event = {}) {
    event.preventDefault ||= () => { event.prevented = true; };
    event.stopPropagation ||= () => { event.stopped = true; };
    event.currentTarget ||= this;
    await this.listeners[type](event);
    return event;
  }
}

function fixture({ fetchImpl, postJSON, confirmAction, setTimeoutImpl } = {}) {
  const ids = [
    'videoScriptMode', 'videoPromptMode', 'videoPromptLabel', 'videoPrompt',
    'videoModels', 'videoProjects', 'videoStudioButton', 'videoDialog', 'videoSettingsFeedback',
    'videoDestination', 'videoWorkingDirectory', 'ltxModelPath', 'videoClose',
    'videoProjectForm', 'videoCreateButton', 'videoTitle', 'videoDuration', 'videoAspect', 'videoFps',
    'videoNarration', 'videoAmbience', 'videoSaveFeedback', 'videoSettingsForm',
    'videoContent', 'videoCreateTab', 'videoUpdatedPromptTab', 'videoProjectsTab', 'videoSetupTab', 'videoCreatePanel', 'videoUpdatedPromptPanel', 'videoProjectsPanel', 'videoSetupPanel', 'videoProjectCount', 'videoProjectsEmpty', 'videoPromptPreview', 'videoDraftButton', 'videoEditTopicButton',
    'videoLicenseForm', 'videoLicenseAcceptance', 'videoLicenseButton', 'videoLicenseFeedback',
  ];
  const nodes = Object.fromEntries(ids.map(id => [id, new FakeNode(id)]));
  nodes.videoPromptLabel.firstChild.textContent = 'Script, topic, or concept';
  nodes.videoCreateButton.textContent = 'Generate project draft';
  nodes.videoUpdatedPromptTab.disabled = true;
  nodes.videoProjectsEmpty.hidden = true;
  nodes.videoPrompt.value = 'A quiet morning';
  nodes.videoTitle.value = 'Morning';
  nodes.videoDuration.value = '30';
  nodes.videoAspect.value = '16:9';
  nodes.videoFps.value = '24';
  nodes.videoNarration.checked = true;
  nodes.videoAmbience.checked = false;
  const settingsSubmit = new FakeNode('button');
  nodes.videoSettingsForm.submitButton = settingsSubmit;
  nodes.videoProjectForm.requestSubmit = async () => nodes.videoProjectForm.fire('submit');
  nodes.videoSettingsForm.querySelector = selector => selector === 'button[type="submit"]' ? settingsSubmit : null;
  const document = {
    getElementById: id => {
      if (!nodes[id]) throw new Error(`Unexpected element: ${id}`);
      return nodes[id];
    },
    createElement: tag => new FakeNode(tag),
  };
  const requests = [];
  const defaultFetch = async url => {
    requests.push(url);
    if (url === '/api/settings') return { ok: true, json: async () => ({ output_directories: { videos: '/exports' }, video_working_directory: '/work', ltx_model_path: '/weights' }) };
    if (url === '/api/video/projects') return { ok: true, json: async () => ({ projects: [], models: [] }) };
    throw new Error(`Unexpected URL ${url}`);
  };
  const defaultPost = async (url, data) => { requests.push({ url, data }); return { project: { id: 'p1', title: 'Morning', mode: 'script', aspect_ratio: '16:9', target_duration: 30, updated_at: 1 } }; };
  const ui = createVideoProjectsUI({ document, fetch: fetchImpl || defaultFetch, postJSON: postJSON || defaultPost, confirmAction: confirmAction || (() => true), setTimeoutImpl });
  ui.bind();
  return { nodes, requests, ui, settingsSubmit };
}

test('application markup loads the tested controller and exposes live save feedback', () => {
  const html = fs.readFileSync(path.join(__dirname, '../../tara/web/index.html'), 'utf8');
  assert.match(html, /<script src="\/video-projects\.js"><\/script>/);
  assert.match(html, /id="videoSaveFeedback" role="status" aria-live="polite"/);
  assert.match(html, /id="videoSettingsFeedback" role="status" aria-live="polite"/);
  assert.match(html, /id="videoLicenseForm"/);
  assert.match(html, /window\.TaraVideoProjects\(/);
  assert.match(html, /role="tablist" aria-label="Video project panes"/);
  assert.match(html, /id="videoUpdatedPromptTab"[^>]*role="tab"/);
  assert.match(html, /id="videoProjectsPanel"[^>]*role="tabpanel"/);
  assert.match(html, /id="videoDraftButton"[^>]*>Generate video draft/);
  assert.ok(html.indexOf('id="videoCreateTab"') < html.indexOf('id="videoProjectForm"'), 'workspace tabs must sit above pane content');
});

test('Settings exposes model choices per capability and a right-aligned defaults action', () => {
  const html=fs.readFileSync(path.join(__dirname,'../../tara/web/index.html'),'utf8');
  assert.match(html,/data-tab="models"[^>]*>AI models/);
  assert.match(html,/id="modelCapabilityList"/);
  assert.match(html,/id="aiModelInventory"/);
  assert.match(html,/id="restoreModelDefaults"[^>]*>Restore defaults/);
  assert.match(html,/id="videoReviewApprovalPercent" min="0" max="100"/);
  assert.match(html,/id="videoReviewMaxIterations" min="1" max="10"/);
  assert.match(html,/iteration limit/);
  assert.match(html,/id="saveVideoReviewApproval"[^>]*>Save review settings/);
  assert.match(html,/id="saveVideoReviewApproval"/);
  assert.match(html,/\/api\/settings\/model-capabilities/);
  assert.match(html,/No compatible model installed/);
  assert.match(html,/id="monthlyModelDiscovery"/);
  assert.match(html,/id="modelDiscoveryInterval"/);
  assert.match(html,/id="modelDiscoveryCheck"[^>]*>Refresh catalog/);
  assert.doesNotMatch(html,/id="modelDiscoverySkip"/);
  assert.match(html,/id="modelDiscoveryPause"[^>]*>Pause refresh/);
  assert.match(html,/Open model catalog/);
  assert.match(html,/Most popular/);
  assert.match(html,/id="modelCatalogSearch"/);
  assert.match(html,/id="modelCatalogTask"/);
  assert.match(html,/Download & use/);
  assert.match(html,/id="recommendedChatModelsHeading">Recommended chat models/);
  assert.match(html,/Open model card or library/);
  assert.match(html,/textChoice\.display_name\|\|textChoice\.name/);
  assert.match(html,/textChoice\.warning/);
  assert.match(html,/Tight memory fit/);
  assert.match(html,/model-setup-warning/);
  assert.match(html,/id="installedChatModels"/);
  assert.ok(html.includes('/api/models/uninstall'));
  assert.match(html,/Currently loaded by Ollama/);
  assert.match(html,/Tara cannot verify whether Ollama is using this model/);
  assert.match(html,/remove\.disabled=assigned\|\|inUse\|\|usageUnknown\|\|operationActive/);
  assert.ok(html.includes('/resume'));
  assert.match(html,/model-setup-pipeline/);
  assert.match(html,/progress_percent/);
  assert.match(html,/no Tara or system restart is needed/);
});

test('mode controls preserve explicit mode labels and placeholders', () => {
  const { nodes } = fixture();
  nodes.videoPromptMode.fire('click');
  assert.equal(nodes.videoScriptMode.attributes['aria-pressed'], 'false');
  assert.equal(nodes.videoPromptMode.attributes['aria-pressed'], 'true');
  assert.equal(nodes.videoPromptLabel.firstChild.textContent, 'Topic or short brief');
  assert.match(nodes.videoPrompt.placeholder, /visual brief/);
  nodes.videoScriptMode.fire('click');
  assert.equal(nodes.videoPromptLabel.firstChild.textContent, 'Script, topic, or concept');
  assert.match(nodes.videoPrompt.placeholder, /Paste a script/);
});

test('opening dialog loads destinations, capabilities, and existing projects', async () => {
  const project = { title: 'Brief', mode: 'prompt', aspect_ratio: '9:16', target_duration: 12, updated_at: 1 };
  const calls = [];
  const fetchImpl = async url => url === '/api/settings'
    ? (calls.push(url), { ok: true, json: async () => ({ output_directories: { videos: '/chosen' }, video_working_directory: '/work', ltx_model_path: '/model' }) })
    : (calls.push(url), { ok: true, json: async () => ({ projects: [project], models: [{ name: 'LTX', status: 'missing_weights', message: 'Choose weights.' }] }) });
  const { nodes, requests } = fixture({ fetchImpl });
  await nodes.videoStudioButton.fire('click');
  assert.equal(nodes.videoDialog.open, true);
  assert.equal(nodes.videoDestination.textContent, 'Final exports destination: /chosen');
  assert.equal(nodes.videoWorkingDirectory.value, '/work');
  assert.equal(nodes.ltxModelPath.value, '/model');
  assert.match(nodes.videoModels.children[0].textContent, /missing weights/);
  assert.equal(nodes.videoProjects.children.length, 1);
  assert.match(nodes.videoProjects.children[0].children[0].textContent, /Video prompt · 9:16 · 12s/);
  assert.deepEqual(calls, ['/api/settings', '/api/video/projects']);
  assert.deepEqual(requests, []);
  assert.equal(nodes.videoSaveFeedback.textContent, '');
});

test('open reports settings and project-list failures inline', async t => {
  await t.test('settings request fails', async () => {
    const fetchImpl = async () => ({ ok: false, json: async () => ({ error: 'settings unavailable' }) });
    const { nodes } = fixture({ fetchImpl });
    await nodes.videoStudioButton.fire('click');
    assert.equal(nodes.videoSaveFeedback.dataset.state, 'error');
    assert.match(nodes.videoSaveFeedback.textContent, /settings unavailable/);
  });
  await t.test('project request fails', async () => {
    const fetchImpl = async url => url === '/api/settings'
      ? { ok: true, json: async () => ({}) }
      : { ok: false, json: async () => ({ error: 'database unavailable' }) };
    const { nodes } = fixture({ fetchImpl });
    await nodes.videoStudioButton.fire('click');
    assert.match(nodes.videoSaveFeedback.textContent, /database unavailable/);
  });
  await t.test('uses a useful fallback if the server omits its error message', async () => {
    const fetchImpl = async () => ({ ok: false, json: async () => ({}) });
    const { nodes } = fixture({ fetchImpl });
    await nodes.videoStudioButton.fire('click');
    assert.match(nodes.videoSaveFeedback.textContent, /Could not load Tara settings/);
  });
});

test('opening dialog supplies fallbacks for unset paths and export location', async () => {
  const fetchImpl = async url => url === '/api/settings'
    ? { ok: true, json: async () => ({}) }
    : { ok: true, json: async () => ({ projects: [], models: [] }) };
  const { nodes } = fixture({ fetchImpl });
  await nodes.videoStudioButton.fire('click');
  assert.match(nodes.videoDestination.textContent, /No video export folder/);
  assert.equal(nodes.videoWorkingDirectory.value, '');
  assert.equal(nodes.ltxModelPath.value, '');
});

test('project listing handles empty projects and absent models', async () => {
  const fetchImpl = async () => ({ ok: true, json: async () => ({}) });
  const { nodes, ui } = fixture({ fetchImpl });
  await ui.loadVideoProjects();
  assert.equal(nodes.videoModels.children.length, 0);
  assert.equal(nodes.videoProjects.children.length, 0);
  assert.equal(nodes.videoProjectsEmpty.hidden, false);
});

test('top-level tabs switch independent workspace panes', async () => {
  const { nodes } = fixture();
  await nodes.videoProjectsTab.fire('click');
  assert.equal(nodes.videoProjectsPanel.hidden, false);
  assert.equal(nodes.videoCreatePanel.hidden, true);
  assert.equal(nodes.videoProjectsTab.attributes['aria-selected'], 'true');
  await nodes.videoSetupTab.fire('click');
  assert.equal(nodes.videoSetupPanel.hidden, false);
  assert.equal(nodes.videoProjectsPanel.hidden, true);
  assert.equal(nodes.videoSetupTab.attributes['aria-selected'], 'true');
  await nodes.videoCreateTab.fire('click');
  assert.equal(nodes.videoCreatePanel.hidden, false);
  assert.equal(nodes.videoSetupPanel.hidden, true);
});

test('prompt mode generates a prompt into its field, then saves from the review tab', async () => {
  const saved = { id: 'p2', title: 'Morning', mode: 'prompt', aspect_ratio: '16:9', target_duration: 30, updated_at: 1 };
  const posted = [];
  const postJSON = async (url, data) => {
    posted.push({ url, data });
    return url === '/api/video/prompt' ? { prompt: 'Wide cinematic sunrise over misty hills.' } : { project: saved };
  };
  const { nodes, requests } = fixture({ postJSON });
  await nodes.videoPromptMode.fire('click');
  assert.equal(nodes.videoCreateButton.textContent, 'Generate prompt for video');
  const event = await nodes.videoProjectForm.fire('submit');
  assert.equal(event.prevented, true);
  assert.equal(posted[0].url, '/api/video/prompt');
  assert.equal(nodes.videoPrompt.value, 'Wide cinematic sunrise over misty hills.');
  assert.equal(nodes.videoPromptPreview.value, nodes.videoPrompt.value);
  assert.equal(nodes.videoUpdatedPromptPanel.hidden, false);
  assert.equal(nodes.videoCreatePanel.hidden, true);
  assert.equal(nodes.videoUpdatedPromptTab.attributes['aria-selected'], 'true');
  assert.equal(nodes.videoUpdatedPromptTab.disabled, false);
  await nodes.videoDraftButton.fire('click');
  assert.equal(posted[1].url, '/api/video/projects');
  assert.equal(posted[1].data.mode, 'prompt');
  assert.equal(posted[1].data.prompt, 'Wide cinematic sunrise over misty hills.');
  assert.equal(nodes.videoProjects.children.length, 0);
  assert.equal(nodes.videoProjectsEmpty.hidden, false);
  assert.equal(nodes.videoProjectsTab.attributes['aria-selected'], 'true');
  assert.equal(nodes.videoPrompt.value, '');
  assert.equal(nodes.videoTitle.value, '');
  assert.equal(nodes.videoSaveFeedback.dataset.state, 'success');
  assert.match(nodes.videoSaveFeedback.textContent, /Draft saved/);
  assert.equal(nodes.videoCreateButton.disabled, false);
  assert.equal(nodes.videoCreateButton.textContent, 'Generate project draft');
  assert.deepEqual(requests, ['/api/video/projects']);
});

test('save failure is visible and preserves prompt text', async () => {
  const postJSON = async () => { throw new Error('disk full'); };
  const { nodes } = fixture({ postJSON });
  await nodes.videoProjectForm.fire('submit');
  assert.equal(nodes.videoSaveFeedback.dataset.state, 'error');
  assert.match(nodes.videoSaveFeedback.textContent, /disk full/);
  assert.equal(nodes.videoPrompt.value, 'A quiet morning');
  assert.equal(nodes.videoCreateButton.disabled, false);
});

test('script mode saves directly with Generate project draft', async () => {
  const { nodes, requests } = fixture();
  assert.equal(nodes.videoCreateButton.textContent, 'Generate project draft');
  await nodes.videoProjectForm.fire('submit');
  assert.equal(requests.find(request => request.url)?.url, '/api/video/projects');
});

test('reopening resets fields and selecting a saved project restores it for updating', async () => {
  const saved = { id: 'draft-1', title: 'Saved', mode: 'prompt', prompt: 'Describe a lake', target_duration: 44, aspect_ratio: '9:16', frame_rate: 30, updated_at: 1, manifest: { narration_requested: true, ambience_requested: true } };
  let projects = [saved];
  const fetchImpl = async url => url === '/api/settings'
    ? { ok: true, json: async () => ({}) }
    : { ok: true, json: async () => ({ projects, models: [] }) };
  const posts = [];
  const postJSON = async (url, data) => { posts.push({ url, data }); return { project: { ...saved, ...data } }; };
  const { nodes } = fixture({ fetchImpl, postJSON });
  nodes.videoStudioButton.fire('click');
  await nodes.videoStudioButton.fire('click');
  assert.equal(nodes.videoTitle.value, '');
  assert.equal(nodes.videoDuration.value, '15');
  assert.equal(nodes.videoNarration.checked, false);
  const row = nodes.videoProjects.children[0];
  await row.children[0].fire('click');
  assert.equal(nodes.videoTitle.value, 'Saved');
  assert.equal(nodes.videoPrompt.value, 'Describe a lake');
  assert.equal(nodes.videoPromptLabel.firstChild.textContent, 'Topic or short brief');
  assert.equal(nodes.videoNarration.checked, true);
  assert.equal(nodes.videoCreateButton.textContent, 'Update project draft');
  assert.equal(nodes.videoUpdatedPromptPanel.hidden, false);
  assert.equal(nodes.videoCreatePanel.hidden, true);
  assert.equal(nodes.videoUpdatedPromptTab.attributes['aria-selected'], 'true');
  await nodes.videoDraftButton.fire('click');
  assert.equal(posts[0].url, '/api/video/projects/update');
  assert.equal(posts[0].data.project_id, 'draft-1');
});

test('opening dialog resets its internal scroll position to the top', async () => {
  const { nodes } = fixture();
  nodes.videoContent.scrollTop = 640;
  await nodes.videoStudioButton.fire('click');
  assert.equal(nodes.videoContent.scrollTop, 0);
});

test('delete confirmation can remove the project and its associated media files', async () => {
  const saved = { id: 'draft-delete', title: 'Remove me', mode: 'script', prompt: 'Script', target_duration: 30, aspect_ratio: '16:9', frame_rate: 24, updated_at: 1, manifest: {} };
  let projects = [saved];
  let deleteBody;
  const fetchImpl = async (url, options = {}) => {
    if (url === '/api/settings') return { ok: true, json: async () => ({}) };
    if (url === '/api/video/projects/draft-delete' && options.method === 'DELETE') { deleteBody=JSON.parse(options.body); projects = []; return { ok: true, json: async () => ({ deleted: true, deleted_media_files:['/exports/a.mp4','/exports/b.png'] }) }; }
    return { ok: true, json: async () => ({ projects, models: [] }) };
  };
  const { nodes } = fixture({ fetchImpl });
  await nodes.videoStudioButton.fire('click');
  const row=nodes.videoProjects.children[0];
  await row.children[1].fire('click');
  const prompt=row.children[5];
  assert.equal(prompt.hidden,false);
  assert.equal(prompt.children[1].children[0].checked,false);
  assert.equal(prompt.children[3].textContent,'Delete draft');
  prompt.children[1].children[0].checked=true;
  await prompt.children[3].fire('click');
  assert.equal(nodes.videoProjects.children.length, 0);
  assert.equal(nodes.videoProjectsEmpty.hidden, false);
  assert.equal(nodes.videoSaveFeedback.dataset.state, 'success');
  assert.match(nodes.videoSaveFeedback.textContent, /Draft deleted/);
  assert.match(nodes.videoSaveFeedback.textContent, /Removed 2 associated media files/);
  assert.equal(deleteBody.delete_media_files,true);
});

test('deleting a project leaves associated files when the checkbox is unchecked', async () => {
  const saved={id:'keep-media',title:'Keep media',mode:'script',prompt:'Script',target_duration:4,aspect_ratio:'16:9',frame_rate:24,updated_at:1,manifest:{}};
  let body;
  let projects=[saved];
  const fetchImpl=async(url,options={})=>{
    if(url==='/api/settings')return {ok:true,json:async()=>({})};
    if(url==='/api/video/projects/keep-media'&&options.method==='DELETE'){body=JSON.parse(options.body);projects=[];return {ok:true,json:async()=>({deleted:true,deleted_media_files:[],kept_media_files:[],failed_media_files:[]})};}
    return {ok:true,json:async()=>({projects,models:[]})};
  };
  const {nodes}=fixture({fetchImpl});
  await nodes.videoStudioButton.fire('click');
  const row=nodes.videoProjects.children[0];
  await row.children[1].fire('click');
  assert.equal(row.children[5].children[1].children[0].checked,false);
  await row.children[5].children[3].fire('click');
  assert.equal(body.delete_media_files,false);
  assert.match(nodes.videoSaveFeedback.textContent,/Draft deleted/);
  assert.doesNotMatch(nodes.videoSaveFeedback.textContent,/Removed/);
});

test('canceling draft deletion does not call delete endpoint', async () => {
  const saved = { id: 'draft-keep', title: 'Keep me', mode: 'script', prompt: 'Script', target_duration: 30, aspect_ratio: '16:9', frame_rate: 24, updated_at: 1, manifest: {} };
  const calls = [];
  const fetchImpl = async (url, options = {}) => {
    calls.push({ url, options });
    if (url === '/api/settings') return { ok: true, json: async () => ({}) };
    return { ok: true, json: async () => ({ projects: [saved], models: [] }) };
  };
  const { nodes } = fixture({ fetchImpl });
  await nodes.videoStudioButton.fire('click');
  const row=nodes.videoProjects.children[0];
  await row.children[1].fire('click');
  await row.children[5].children[2].fire('click');
  assert.equal(calls.some(call => call.options.method === 'DELETE'), false);
  assert.equal(nodes.videoProjects.children.length, 1);
});

test('delete failure reports the reason and reenables the delete button', async () => {
  const saved = { id: 'draft-fail', title: 'Keep me', mode: 'script', prompt: 'Script', target_duration: 30, aspect_ratio: '16:9', frame_rate: 24, updated_at: 1, manifest: {} };
  const fetchImpl = async (url,options={}) => {
    if (url === '/api/settings') return { ok: true, json: async () => ({}) };
    if (url === '/api/video/projects/draft-fail' && options.method==='DELETE') return { ok: false, json: async () => ({ error: 'project is locked' }) };
    return { ok: true, json: async () => ({ projects: [saved], models: [] }) };
  };
  const { nodes } = fixture({ fetchImpl });
  await nodes.videoStudioButton.fire('click');
  const deleteButton = nodes.videoProjects.children[0].children[1];
  await deleteButton.fire('click');
  const confirm=nodes.videoProjects.children[0].children[5].children[3];
  await confirm.fire('click');
  assert.equal(deleteButton.disabled, false);
  assert.equal(nodes.videoSaveFeedback.dataset.state, 'error');
  assert.match(nodes.videoSaveFeedback.textContent, /project is locked/);
});

test('edited generated prompt synchronizes between the Create and Updated prompt panes', async () => {
  const { nodes } = fixture({ postJSON: async () => ({ prompt: 'Generated prompt' }) });
  await nodes.videoPromptMode.fire('click');
  await nodes.videoProjectForm.fire('submit');
  nodes.videoPrompt.value = 'Edited cinematic prompt';
  await nodes.videoPrompt.fire('input');
  assert.equal(nodes.videoPromptPreview.value, 'Edited cinematic prompt');
  nodes.videoPromptPreview.value = 'Reviewed in second tab';
  await nodes.videoPromptPreview.fire('input');
  assert.equal(nodes.videoPrompt.value, 'Reviewed in second tab');
});

test('prompt generation failure leaves the topic visible and reports the model error', async () => {
  const { nodes } = fixture({ postJSON: async () => { throw new Error('Ollama is offline'); } });
  await nodes.videoPromptMode.fire('click');
  await nodes.videoProjectForm.fire('submit');
  assert.equal(nodes.videoPrompt.value, 'A quiet morning');
  assert.equal(nodes.videoUpdatedPromptTab.disabled, true);
  assert.equal(nodes.videoSaveFeedback.dataset.state, 'error');
  assert.match(nodes.videoSaveFeedback.textContent, /Ollama is offline/);
  assert.equal(nodes.videoCreateButton.disabled, false);
});

test('saving reloads the authoritative project list from persistence', async () => {
  const { nodes } = fixture();
  const older = new FakeNode('li'); older.textContent = 'Existing project';
  const another = new FakeNode('li'); another.textContent = 'Another project';
  nodes.videoProjects.replaceChildren(older, another);
  await nodes.videoProjectForm.fire('submit');
  assert.equal(nodes.videoProjects.children.length, 0);
  assert.equal(nodes.videoProjectsEmpty.hidden, false);
});

test('saving local settings reloads capability list and reports success', async () => {
  const { nodes, requests } = fixture();
  nodes.videoWorkingDirectory.value = '/work';
  nodes.ltxModelPath.value = '/weights';
  await nodes.videoSettingsForm.fire('submit');
  assert.equal(requests[0].url, '/api/video/settings');
  assert.equal(requests[0].data.working_directory, '/work');
  assert.equal(nodes.videoSettingsFeedback.dataset.state, 'success');
  assert.match(nodes.videoSettingsFeedback.textContent, /settings saved/i);
  assert.equal(nodes.videoSettingsForm.submitButton.disabled, false);
});

test('settings failure is visible and reenables the settings button', async () => {
  const postJSON = async () => { throw new Error('folder is not allowed'); };
  const { nodes } = fixture({ postJSON });
  await nodes.videoSettingsForm.fire('submit');
  assert.equal(nodes.videoSettingsFeedback.dataset.state, 'error');
  assert.match(nodes.videoSettingsFeedback.textContent, /folder is not allowed/);
  assert.equal(nodes.videoSettingsForm.submitButton.disabled, false);
});

test('model terms require an explicit checked acknowledgement before enabling generation', async () => {
  const posted = [];
  const fetchImpl = async url => url === '/api/settings'
    ? { ok: true, json: async () => ({}) }
    : { ok: true, json: async () => ({ projects: [], models: [{ id: 'ltx23_mlx_q4', status: 'license_required', generation_enabled: false, message: 'Review both terms.' }] }) };
  const postJSON = async (url, data) => { posted.push({ url, data }); return { acknowledged: true }; };
  const { nodes } = fixture({ fetchImpl, postJSON });
  await nodes.videoStudioButton.fire('click');
  await nodes.videoLicenseForm.fire('submit');
  assert.equal(posted.length, 0);
  assert.equal(nodes.videoLicenseFeedback.dataset.state, 'error');
  nodes.videoLicenseAcceptance.checked = true;
  await nodes.videoLicenseForm.fire('submit');
  assert.equal(posted[0].url, '/api/video/license');
  assert.deepEqual(posted[0].data, { ltx: true, gemma: true });
  assert.equal(nodes.videoLicenseFeedback.dataset.state, 'success');
});

test('license acknowledgement failures remain visible and retryable', async () => {
  const { nodes } = fixture({ postJSON: async () => { throw new Error('settings file is read-only'); } });
  await nodes.videoStudioButton.fire('click');
  nodes.videoLicenseAcceptance.checked = true;
  await nodes.videoLicenseForm.fire('submit');
  assert.equal(nodes.videoLicenseFeedback.dataset.state, 'error');
  assert.match(nodes.videoLicenseFeedback.textContent, /read-only/);
  assert.equal(nodes.videoLicenseButton.disabled, false);
});

test('generation action polls local job status and refreshes completed projects', async () => {
  const project = { id: 'ready', title: 'Fox', mode: 'script', prompt: 'A fox', target_duration: 4, aspect_ratio: '16:9', frame_rate: 24, updated_at: 1, status: 'draft', manifest: {} };
  const fetchImpl = async url => {
    if (url === '/api/video/jobs/job-1') return { ok: true, json: async () => ({ status: 'complete', output_path: '/exports/fox.mp4' }) };
    if (url === '/api/settings') return { ok: true, json: async () => ({}) };
    return { ok: true, json: async () => ({ projects: [project], models: [{ id: 'ltx23_mlx_q4', generation_enabled: true, status: 'ready_for_test', message: 'Ready.' }] }) };
  };
  const postJSON = async () => ({ job_id: 'job-1' });
  const { nodes } = fixture({ fetchImpl, postJSON });
  await nodes.videoStudioButton.fire('click');
  const row = nodes.videoProjects.children[0];
  await row.children[2].fire('click');
  assert.match(row.children[4].textContent, /fox.mp4/);
  assert.equal(nodes.videoProjectsTab.attributes['aria-selected'], 'true');
  assert.equal(nodes.videoSaveFeedback.dataset.state, 'success');
});

test('Generate video changes to Generating while the local job is active', async () => {
  const project={id:'active',title:'Active',mode:'script',prompt:'A fox',target_duration:4,aspect_ratio:'16:9',frame_rate:24,updated_at:1,status:'draft',manifest:{}};
  const scheduled=[];
  const fetchImpl=async url=>url==='/api/video/jobs/job-active'
    ? {ok:true,json:async()=>({status:'running',progress:'Denoising frames…'})}
    : url==='/api/settings'?{ok:true,json:async()=>({})}
      : {ok:true,json:async()=>({projects:[project],models:[{id:'ltx23_mlx_q4',generation_enabled:true,status:'ready_for_test',message:'Ready.'}]})};
  const {nodes}=fixture({fetchImpl,postJSON:async()=>({job_id:'job-active'}),setTimeoutImpl:callback=>scheduled.push(callback)});
  await nodes.videoStudioButton.fire('click');
  const row=nodes.videoProjects.children[0];
  await row.children[2].fire('click');
  assert.equal(row.children[2].textContent,'Generating…');
  assert.equal(row.children[2].disabled,true);
  assert.match(row.children[4].textContent,/Denoising frames/);
  assert.equal(row.children[3].textContent,'Cancel generation');
  assert.equal(row.children[3].hidden,false);
});

test('cancel generation requests stop asynchronously and leaves the project as a draft', async () => {
  const project={id:'cancel-me',title:'Cancel me',mode:'script',prompt:'A dog',target_duration:30,aspect_ratio:'16:9',frame_rate:24,updated_at:1,status:'draft',manifest:{}};
  const calls=[];let statusReads=0;const scheduled=[];
  const fetchImpl=async url=>url==='/api/video/jobs/job-cancel'
    ? {ok:true,json:async()=>++statusReads===1?{status:'running',progress:'Rendering frames…'}:{status:'cancelled',progress:'Generation cancelled; the project is a draft again.'}}
    : url==='/api/settings'?{ok:true,json:async()=>({})}
      : {ok:true,json:async()=>({projects:[project],models:[{id:'ltx23_mlx_q4',generation_enabled:true,status:'ready_for_test',message:'Ready.'}]})};
  const postJSON=async(url,data)=>{calls.push({url,data});return url==='/api/video/generate'?{job_id:'job-cancel'}:{job_id:'job-cancel',status:'cancelling'};};
  const {nodes}=fixture({fetchImpl,postJSON,setTimeoutImpl:callback=>scheduled.push(callback)});
  await nodes.videoStudioButton.fire('click');
  const row=nodes.videoProjects.children[0];
  await row.children[2].fire('click');
  assert.equal(row.children[3].hidden,false);
  await row.children[3].fire('click');
  assert.equal(calls[1].url,'/api/video/jobs/job-cancel/cancel');
  assert.equal(row.children[3].textContent,'Cancel generation');
  assert.equal(row.children[3].hidden,true);
  assert.equal(nodes.videoSaveFeedback.dataset.state,'success');
  assert.equal(scheduled.length,1);
});

test('projects over the 30 second generation limit are disabled with a clear edit hint', async () => {
  const project={id:'too-long',title:'Long',mode:'script',prompt:'A fox',target_duration:31,aspect_ratio:'16:9',frame_rate:24,updated_at:1,status:'draft',manifest:{}};
  const fetchImpl=async url=>url==='/api/settings'?{ok:true,json:async()=>({})}:{ok:true,json:async()=>({projects:[project],models:[{id:'ltx23_mlx_q4',generation_enabled:true,status:'available',message:'Ready.'}]})};
  const {nodes}=fixture({fetchImpl});
  await nodes.videoStudioButton.fire('click');
  const generate=nodes.videoProjects.children[0].children[2];
  assert.equal(generate.textContent,'Edit to ≤30s to generate');
  assert.equal(generate.disabled,true);
  assert.match(generate.title,/up to 30 seconds/);
});

test('generated project displays the score, threshold, and balanced dimension scores', async () => {
  const project={id:'reviewed',title:'Reviewed',mode:'script',prompt:'Fox',target_duration:15,aspect_ratio:'16:9',frame_rate:24,updated_at:1,status:'generated',manifest:{exports:[{path:'/exports/reviewed.mp4',created_by:'tara',quality_review:{status:'attention',score:72,approval_percent:95,transitions_checked:359,transitions:[{frame:100,score:72,character_score:72,background_score:72}],anomalies:[{frame:100,score:72}]}}]}};
  const fetchImpl=async url=>url==='/api/settings'?{ok:true,json:async()=>({})}:{ok:true,json:async()=>({projects:[project],models:[]})};
  const {nodes}=fixture({fetchImpl});
  await nodes.videoStudioButton.fire('click');
  const row=nodes.videoProjects.children[0];
  assert.match(row.children[4].textContent,/Frame review needs attention/);
  assert.match(row.children[4].textContent,/72\/100 \(threshold 95%, character 72, background 72\)/);
  assert.match(row.children[4].textContent,/character 72, background 72/);
  assert.match(row.children[4].textContent,/reviewed\.mp4/);
});

test('generation start failure restores Generate video and keeps an actionable message', async () => {
  const project={id:'start-fail',title:'Fox',mode:'script',prompt:'Fox',target_duration:4,aspect_ratio:'16:9',frame_rate:24,updated_at:1,status:'draft',manifest:{}};
  const fetchImpl=async url=>url==='/api/settings'?{ok:true,json:async()=>({})}:{ok:true,json:async()=>({projects:[project],models:[{id:'ltx23_mlx_q4',generation_enabled:true,status:'ready_for_test',message:'Ready.'}]})};
  const {nodes}=fixture({fetchImpl,postJSON:async()=>{throw new Error('disk unavailable');}});
  await nodes.videoStudioButton.fire('click');
  const row=nodes.videoProjects.children[0];
  await row.children[2].fire('click');
  assert.equal(row.children[2].textContent,'Generate video');
  assert.equal(row.children[2].disabled,false);
  assert.match(row.children[4].textContent,/disk unavailable/);
});

test('generation failure keeps the saved draft and reports local model errors', async () => {
  const project = { id: 'bad', title: 'Fox', mode: 'script', prompt: 'A fox', target_duration: 4, aspect_ratio: '16:9', frame_rate: 24, updated_at: 1, status: 'draft', manifest: {} };
  const fetchImpl = async url => url === '/api/video/jobs/job-fail'
    ? { ok: true, json: async () => ({ status: 'failed', progress: 'Metal memory allocation failed.' }) }
    : url === '/api/settings' ? { ok: true, json: async () => ({}) }
      : { ok: true, json: async () => ({ projects: [project], models: [{ id: 'ltx23_mlx_q4', generation_enabled: true, status: 'ready_for_test', message: 'Ready.' }] }) };
  const { nodes } = fixture({ fetchImpl, postJSON: async () => ({ job_id: 'job-fail' }) });
  await nodes.videoStudioButton.fire('click');
  const row = nodes.videoProjects.children[0];
  await row.children[2].fire('click');
  assert.equal(row.children[0].disabled, false);
  assert.equal(row.children[3].hidden,true);
  assert.match(row.children[4].textContent, /Metal memory allocation failed/);
});

test('generation progress schedules another status poll and reports polling errors', async () => {
  const project = { id: 'running', title: 'Fox', mode: 'script', prompt: 'A fox', target_duration: 4, aspect_ratio: '16:9', frame_rate: 24, updated_at: 1, status: 'draft', manifest: {} };
  const scheduled = [];
  let failPoll = false;
  const fetchImpl = async url => {
    if (url === '/api/video/jobs/job-running') return failPoll
      ? { ok: false, json: async () => ({ error: 'temporary connection failure' }) }
      : { ok: true, json: async () => ({ status: 'running', progress: 'Denoising frames…' }) };
    if (url === '/api/settings') return { ok: true, json: async () => ({}) };
    return { ok: true, json: async () => ({ projects: [project], models: [{ id: 'ltx23_mlx_q4', generation_enabled: true, status: 'ready_for_test', message: 'Ready.' }] }) };
  };
  const { nodes } = fixture({ fetchImpl, postJSON: async () => ({ job_id: 'job-running' }), setTimeoutImpl: callback => scheduled.push(callback) });
  await nodes.videoStudioButton.fire('click');
  const row = nodes.videoProjects.children[0];
  await row.children[2].fire('click');
  assert.match(row.children[4].textContent, /Denoising frames/);
  assert.equal(scheduled.length, 1);
  failPoll = true;
  scheduled[0]();
  await new Promise(resolve => setImmediate(resolve));
  assert.match(row.children[4].textContent, /temporary connection failure/);
});

test('generated projects are no longer draft-selectable', async () => {
  const generated = { id: 'done', title: 'Completed', mode: 'script', prompt: 'Scene', target_duration: 4, aspect_ratio: '16:9', frame_rate: 24, updated_at: 1, status: 'generated', manifest: { exports: [{ path: '/exports/completed.mp4' }] } };
  const generating = { ...generated, id: 'busy', title: 'Rendering', status: 'generating', manifest: {} };
  const fetchImpl = async url => url === '/api/settings' ? { ok: true, json: async () => ({}) }
    : { ok: true, json: async () => ({ projects: [generated, generating], models: [] }) };
  const { nodes } = fixture({ fetchImpl });
  await nodes.videoStudioButton.fire('click');
  const row = nodes.videoProjects.children[0];
  assert.equal(row.children[0].disabled, true);
  assert.equal(row.children[1].textContent, 'Delete project');
  assert.equal(row.children[5].children[3].textContent,'Delete project');
  assert.match(row.children[4].textContent, /completed.mp4/);
  assert.equal(nodes.videoProjects.children[1].children[0].disabled, true);
  assert.equal(nodes.videoProjects.children[1].children[1].disabled, true);
});

test('Tara-generated project exposes a section replacement action and preserves new-version feedback', async () => {
  const generated = { id:'generated',title:'Fox',mode:'script',prompt:'Fox in snow',target_duration:4,aspect_ratio:'16:9',frame_rate:24,updated_at:1,status:'generated',manifest:{exports:[{path:'/exports/fox.mp4',created_by:'tara'}]} };
  const fetchImpl = async url => url === '/api/video/jobs/section-job'
    ? {ok:true,json:async()=>({status:'complete',output_path:'/exports/fox-section-update.mp4'})}
    : url === '/api/settings' ? {ok:true,json:async()=>({})}
      : {ok:true,json:async()=>({projects:[generated],models:[]})};
  const calls=[];
  const {nodes}=fixture({fetchImpl,postJSON:async(url,data)=>{calls.push({url,data});return {job_id:'section-job'};}});
  await nodes.videoStudioButton.fire('click');
  const row=nodes.videoProjects.children[0];
  const panel=row.children[6];
  assert.equal(panel.children[5].textContent,'Update selected section');
  panel.children[1].value='0'; panel.children[2].value='1'; panel.children[3].value='2.5'; panel.children[4].value='A fox runs through fresh snow';
  await panel.children[5].fire('click');
  assert.equal(calls[0].url,'/api/video/segments/update');
  assert.deepEqual(calls[0].data,{project_id:'generated',export_index:0,start:'1',end:'2.5',prompt:'A fox runs through fresh snow'});
  assert.match(panel.children[7].textContent,/fox-section-update.mp4/);
});

test('section update failure reports the renderer error and reenables retry', async () => {
  const generated={id:'generated',title:'Fox',mode:'script',prompt:'Fox',target_duration:4,aspect_ratio:'16:9',frame_rate:24,updated_at:1,status:'generated',manifest:{exports:[{path:'/exports/fox.mp4',created_by:'tara'}]}};
  const scheduled=[];
  let poll=0;
  const fetchImpl=async url=>url==='/api/video/jobs/failed-section'
    ? (++poll===1?{ok:true,json:async()=>({status:'running',progress:'Rendering…'})}:{ok:true,json:async()=>({status:'failed',progress:'LTX failed to load.'})})
    : url==='/api/settings'?{ok:true,json:async()=>({})}:{ok:true,json:async()=>({projects:[generated],models:[]})};
  const {nodes}=fixture({fetchImpl,postJSON:async()=>({job_id:'failed-section'}),setTimeoutImpl:callback=>scheduled.push(callback)});
  await nodes.videoStudioButton.fire('click');
  const panel=nodes.videoProjects.children[0].children[6];
  panel.children[1].value='0';panel.children[2].value='1';panel.children[3].value='2';panel.children[4].value='A changed shot';
  await panel.children[5].fire('click');
  assert.equal(panel.children[5].disabled,true);
  scheduled[0](); await new Promise(resolve=>setImmediate(resolve));
  assert.equal(panel.children[5].disabled,false);
  assert.match(panel.children[7].textContent,/LTX failed to load/);
});

test('section update cancellation keeps the original generated project', async () => {
  const generated={id:'generated',title:'Fox',mode:'script',prompt:'Fox',target_duration:4,aspect_ratio:'16:9',frame_rate:24,updated_at:1,status:'generated',manifest:{exports:[{path:'/exports/fox.mp4',created_by:'tara'}]}};
  const scheduled=[]; const calls=[]; let poll=0;
  const fetchImpl=async url=>url==='/api/video/jobs/section-cancel'
    ? (++poll===1?{ok:true,json:async()=>({status:'running',progress:'Rendering…'})}:{ok:true,json:async()=>({status:'cancelled',progress:'Section update cancelled; original video preserved.'})})
    : url==='/api/settings'?{ok:true,json:async()=>({})}:{ok:true,json:async()=>({projects:[generated],models:[]})};
  const {nodes}=fixture({fetchImpl,postJSON:async(url,data)=>{calls.push({url,data});return {job_id:'section-cancel'};},setTimeoutImpl:callback=>scheduled.push(callback)});
  await nodes.videoStudioButton.fire('click');
  const panel=nodes.videoProjects.children[0].children[6];
  await panel.children[5].fire('click');
  assert.equal(panel.children[6].hidden,false);
  scheduled[0](); await new Promise(resolve=>setImmediate(resolve));
  await panel.children[6].fire('click');
  assert.equal(calls[1].url,'/api/video/jobs/section-cancel/cancel');
  assert.match(panel.children[7].textContent,/original video preserved/);
  assert.equal(panel.children[5].disabled,false);
  assert.equal(panel.children[6].hidden,true);
});

test('close button closes the project dialog', async () => {
  const { nodes } = fixture();
  nodes.videoDialog.showModal();
  await nodes.videoClose.fire('click');
  assert.equal(nodes.videoDialog.open, false);
});
