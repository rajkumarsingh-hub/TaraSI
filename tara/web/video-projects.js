/* Video project dialog controller. Kept separate for focused browser tests. */
(function exposeVideoProjects(root, factory) {
  if (typeof module === 'object' && module.exports) module.exports = factory;
  root.TaraVideoProjects = factory;
})(globalThis, function createVideoProjectsUI({ document, fetch, postJSON, ensureConversation, confirmAction = message => globalThis.confirm(message), setTimeoutImpl = (...args) => globalThis.setTimeout(...args) }) {
  let videoMode = 'script';
  let activeProjectId = null;
  let promptReady = false;
  let activePane = 'create';
  let videoCharacters = [];
  let sourceBrief = '';
  let editingVideoCharacterId = '';
  let storyPlanRegenerated = false;
  let storyPlan = null;
  let storyPlanOriginalText = '';
  let draftSaveTimer = null;
  let baselinePayload = null;
  const unsavedDraftKey = conversationId => `tara.video.unsaved.${conversationId}`;
  const savedProjectKey = conversationId => `tara.video.saved.${conversationId}`;

  function hasUnsavedDraft(conversationId) {
    if (!conversationId) return false;
    try { return Boolean(globalThis.localStorage.getItem(unsavedDraftKey(conversationId))); } catch { return false; }
  }

  function stashDraft(conversationId, title = '') {
    if (!conversationId) return;
    if (draftSaveTimer) globalThis.clearTimeout(draftSaveTimer);
    draftSaveTimer = null;
    try { const payload = projectPayload(); if (title) payload.title = title; globalThis.localStorage.setItem(unsavedDraftKey(conversationId), JSON.stringify(payload)); } catch {}
  }

  function discardDraft(conversationId) {
    if (!conversationId) return;
    if (draftSaveTimer) globalThis.clearTimeout(draftSaveTimer);
    draftSaveTimer = null;
    try { globalThis.localStorage.removeItem(unsavedDraftKey(conversationId)); } catch {}
  }

  function markSavedProject(conversationId) {
    if (!conversationId) return;
    discardDraft(conversationId);
    try { globalThis.localStorage.setItem(savedProjectKey(conversationId), 'true'); } catch {}
  }

  function hasSavedProject(conversationId) {
    if (!conversationId) return false;
    try { return globalThis.localStorage.getItem(savedProjectKey(conversationId)) === 'true'; } catch { return false; }
  }

  function unsavedDraftTitles(excludeId = '') {
    try {
      return Object.keys(globalThis.localStorage).filter(key => key.startsWith('tara.video.unsaved.')).flatMap(key => {
        const id = key.slice('tara.video.unsaved.'.length);
        if (id === excludeId) return [];
        try { const payload = JSON.parse(globalThis.localStorage.getItem(key) || 'null'); return payload?.title ? [{ id, title: String(payload.title) }] : []; } catch { return []; }
      });
    } catch { return []; }
  }

  function listUnsavedDrafts(excludeId = '') {
    try {
      return Object.keys(globalThis.localStorage).filter(key => key.startsWith('tara.video.unsaved.')).flatMap(key => {
        const id = key.slice('tara.video.unsaved.'.length);
        if (id === excludeId) return [];
        try {
          const payload = JSON.parse(globalThis.localStorage.getItem(key) || 'null');
          if (!payload || typeof payload !== 'object') return [];
          return [{ id, title: String(payload.title || 'Unsaved video project'), updatedAt: Number(payload.updated_at || 0) }];
        } catch { return []; }
      }).sort((a, b) => a.title.localeCompare(b.title));
    } catch { return []; }
  }

  function forgetConversation(conversationId) {
    discardDraft(conversationId);
    if (conversationId) try { globalThis.localStorage.removeItem(savedProjectKey(conversationId)); } catch {}
  }

  function restoreDraft(conversationId) {
    if (!conversationId) return false;
    let payload;
    try { payload = JSON.parse(globalThis.localStorage.getItem(unsavedDraftKey(conversationId)) || 'null'); } catch { return false; }
    if (!payload || typeof payload !== 'object') return false;
    activeProjectId = null;
    document.getElementById('videoProjectForm').dataset.activeProjectId = '';
    videoMode = payload.mode === 'prompt' ? 'prompt' : 'script';
    sourceBrief = String(payload.source_brief || '');
    storyPlan = payload.story_plan || null;
    storyPlanOriginalText = String(payload.story_plan_prompt_original || '');
    storyPlanRegenerated = Boolean(payload.refresh_story_plan);
    promptReady = Boolean(storyPlan);
    renderStoryPlan(storyPlan);
    setVideoMode(videoMode);
    setVideoProjectTitle(String(payload.title || ''));
    document.getElementById('videoPrompt').value = String(payload.prompt || '');
    document.getElementById('videoDuration').value = String(payload.target_duration || '15');
    document.getElementById('videoAspect').value = String(payload.aspect_ratio || '16:9');
    document.getElementById('videoFps').value = String(payload.frame_rate || '24');
    document.getElementById('videoResolution').value = String(payload.resolution || '320p');
    document.getElementById('videoNarration').checked = Boolean(payload.narration);
    document.getElementById('videoAmbience').checked = Boolean(payload.ambience);
    document.getElementById('videoSubtitles').checked = true;
    document.getElementById('videoLipSynced').checked = Boolean(payload.lip_synced);
    setVideoPromptPreview(String(payload.prompt || ''));
    setButtonLabel(document.getElementById('videoCreateButton'), videoMode === 'script' ? 'Save video draft' : 'Generate story plan with Tara');
    setButtonLabel(document.getElementById('videoDraftButton'), 'Save video draft');
    document.getElementById('videoUpdatedPromptTab').disabled = !promptReady;
    const wantedCharacters = new Set(payload.character_ids || []);
    const characterSelect = optionalNode('videoCharacterChoices');
    if (characterSelect?.options) for (const option of characterSelect.options) option.selected = wantedCharacters.has(option.value);
    const form = document.getElementById('videoProjectForm');
    form.dataset.dirty = 'true';
    form.dataset.conversationId = conversationId;
    setPane(promptReady ? 'prompt' : 'create');
    return true;
  }

  function setVideoProjectTitle(value) {
    optionalNode('videoProjectNameControl')?.dispatchEvent(new CustomEvent('tara:video-project-title-state', { detail: { value } }));
  }

  function markProjectDirty() {
    const form = document.getElementById('videoProjectForm');
    const changed = baselinePayload !== JSON.stringify(projectPayload());
    form.dataset.dirty = String(changed);
    if (draftSaveTimer) globalThis.clearTimeout(draftSaveTimer);
    if (changed) { const conversationId = form.dataset.conversationId; draftSaveTimer = globalThis.setTimeout(() => stashDraft(conversationId), 250); }
    else discardDraft(form.dataset.conversationId);
  }

  function hasUnsavedChanges() {
    const form = document.getElementById('videoProjectForm');
    return form.dataset.dirty === 'true' && baselinePayload !== JSON.stringify(projectPayload());
  }

  function optionalNode(id) {
    try { return document.getElementById(id); } catch { return null; }
  }

  function setButtonLabel(button, label) {
    const mount = button?.querySelector('[data-button-label]');
    if (!mount) { if (button) button.textContent = label; return; }
    mount.dataset.buttonLabel = label;
    mount.dispatchEvent(new CustomEvent('tara:video-create-button-label', { detail: { label } }));
  }

  function setVideoPromptPreview(value) {
    const mount = optionalNode('videoPromptPreviewMount');
    if (!mount) return;
    mount.dataset.value = value;
    mount.dispatchEvent(new CustomEvent('tara:video-prompt-preview-value', { detail: { value } }));
    const planMount = optionalNode('videoStoryPlanContentMount');
    if (planMount) planMount.dataset.originalPrompt = storyPlanOriginalText;
  }

  function selectedCharacterIds() {
    const select = optionalNode('videoCharacterChoices');
    return select?.options ? Array.from(select.options).filter(option => option.selected).map(option => option.value) : [];
  }

  function renderStoryPlan(plan) {
    storyPlan = plan || null;
    const content = optionalNode('videoStoryPlanContentMount');
    if (content) { content.dataset.storyPlan = JSON.stringify(storyPlan); content.dataset.originalPrompt = storyPlanOriginalText; }
    const CustomEventInFrame = document.defaultView?.CustomEvent;
    if (CustomEventInFrame) {
      const event = new CustomEventInFrame('tara:video-story-plan', { detail: { plan: storyPlan } });
      document.dispatchEvent(event);
    }
  }

  const panes = {
    create: ['videoCreateTab', 'videoCreatePanel'],
    prompt: ['videoUpdatedPromptTab', 'videoUpdatedPromptPanel'],
    projects: ['videoProjectsTab', 'videoProjectsPanel'],
    setup: ['videoSetupTab', 'videoSetupPanel'],
  };

  function setPane(name) {
    const nav = document.querySelector('.video-tabs');
    const workspaceTitle = optionalNode('workspaceTitle');
    const workspaceSubtitle = optionalNode('workspaceSubtitle');
    const paneTitles = { create: 'Create', prompt: 'Story plan', projects: 'Saved projects', setup: 'Local Setup' };
    const paneSubtitles = { create: 'Plan scenes and create a video', prompt: 'Review and refine the generated story plan', projects: 'Continue or update a saved video project', setup: 'Configure local video generation' };
    if (name === 'library') {
      activePane = name;
      if (nav) nav.dataset.activePane = name;
      const section = document.querySelector('#videoSidebarContent [data-studio-section][aria-current="page"]')?.dataset.studioSection || 'images';
      const sectionTitles = { images: 'Images', videos: 'Videos', characters: 'Characters', bin: 'Temporary Bin' };
      workspaceTitle?.dispatchEvent(new CustomEvent('tara:workspace-title', { detail: { text: `Video Studio - ${sectionTitles[section] || 'Images'}` } }));
      workspaceSubtitle?.dispatchEvent(new CustomEvent('tara:workspace-subtitle', { detail: { text: section === 'bin' ? 'Restore or permanently remove studio items' : `Manage ${sectionTitles[section]?.toLowerCase() || 'images'} in the studio library` } }));
      nav?.dispatchEvent(new CustomEvent('tara:video-pane-state', { detail: { pane: 'library' } }));
      return;
    }
    if (!panes[name]) return;
    activePane = name;
    if (nav) nav.dataset.activePane = name;
    workspaceTitle?.dispatchEvent(new CustomEvent('tara:workspace-title', { detail: { text: `Video Studio - ${paneTitles[name] || 'Create'}` } }));
    workspaceSubtitle?.dispatchEvent(new CustomEvent('tara:workspace-subtitle', { detail: { text: paneSubtitles[name] || paneSubtitles.create } }));
    const studioSettingsButton = optionalNode('videoSidebarStudio');
    if (studioSettingsButton) studioSettingsButton.setAttribute('aria-current', name === 'setup' ? 'page' : 'false');
    for (const id of ['studioSidebarImages','studioSidebarVideos','studioSidebarCharacters']) {
      const button = optionalNode(id);
      if (button) button.setAttribute('aria-current', 'false');
    }
    nav?.dispatchEvent(new CustomEvent('tara:video-pane-state', { detail: { pane: name } }));
  }

  document.querySelector('.video-tabs')?.addEventListener('tara:video-tab-request', event => {
    const tab = event.detail?.tab;
    const pane = { create: 'create', prompt: 'prompt', projects: 'projects', setup: 'setup' }[tab];
    if (pane) setPane(pane);
  });

  function setVideoFeedback(id, message, state = '') {
    const node = document.getElementById(id);
    if (state) node.dataset.state = state;
    else delete node.dataset.state;
    if (node.dataset.reactVideoFeedback === 'true') node.dispatchEvent(new CustomEvent('tara:video-feedback-state', {detail:{message,state}}));
    else node.textContent = message;
  }

  function setVideoMode(mode) {
    videoMode = mode;
    const modeControl = document.getElementById('videoModeControl');
    if (modeControl) {
      modeControl.dataset.videoMode = mode;
      modeControl.dispatchEvent(new CustomEvent('tara:video-mode-state', { detail: { mode } }));
    }
    setButtonLabel(document.getElementById('videoCreateButton'), activeProjectId ? 'Update project draft' : mode === 'script' ? 'Save video draft' : 'Generate story plan with Tara');
    if (mode !== 'prompt' && !activeProjectId) promptReady = false;
  }

  function resetProjectForm() {
    activeProjectId = null;
    promptReady = false;
    sourceBrief = '';
    storyPlanRegenerated = false;
    storyPlanOriginalText = '';
    const projectForm = document.getElementById('videoProjectForm');
    projectForm.dataset.dirty = 'false';
    projectForm.dataset.activeProjectId = '';
    projectForm.dataset.conversationId = '';
    renderStoryPlan(null);
    setVideoMode('script');
    setVideoProjectTitle('');
    document.getElementById('videoPrompt').value = '';
    document.getElementById('videoDuration').value = '15';
    document.getElementById('videoAspect').value = '16:9';
    document.getElementById('videoFps').value = '24';
    document.getElementById('videoResolution').value = '320p';
    document.getElementById('videoNarration').checked = false;
    document.getElementById('videoAmbience').checked = false;
    document.getElementById('videoSubtitles').checked = true;
    document.getElementById('videoLipSynced').checked = false;
    setButtonLabel(document.getElementById('videoCreateButton'), videoMode === 'script' ? 'Save video draft' : 'Generate story plan with Tara');
    document.getElementById('videoUpdatedPromptTab').disabled = true;
    setVideoPromptPreview('');
    const characterSelect = optionalNode('videoCharacterChoices');
    if (characterSelect?.options) for (const option of characterSelect.options) option.selected = false;
    setPane('create');
    document.dispatchEvent(new CustomEvent('tara:video-project-selection-state', { detail: { projectId: '' } }));
    baselinePayload = JSON.stringify(projectPayload());
  }

  function projectPayload() {
    const fieldValue = (id, fallback = '') => document.getElementById(id)?.value ?? fallback;
    const fieldChecked = (id, fallback = false) => document.getElementById(id)?.checked ?? fallback;
    const prompt = fieldValue('videoPrompt');
    return {
      mode: videoMode,
      title: fieldValue('videoTitle'),
      prompt,
      source_brief: sourceBrief,
      story_plan: storyPlan,
      story_plan_prompt_original: storyPlanOriginalText,
      story_plan_text_edited: Boolean(storyPlan && prompt !== storyPlanOriginalText),
      refresh_story_plan: storyPlanRegenerated,
      refresh_character_snapshots: storyPlanRegenerated,
      target_duration: fieldValue('videoDuration', '15'),
      aspect_ratio: fieldValue('videoAspect', '16:9'),
      frame_rate: fieldValue('videoFps', '24'),
      resolution: fieldValue('videoResolution', '320p'),
      narration: fieldChecked('videoNarration'),
      ambience: fieldChecked('videoAmbience'),
      subtitles: true,
      lip_synced: fieldChecked('videoLipSynced'),
      character_ids: selectedCharacterIds(),
    };
  }

  function selectProject(project) {
    activeProjectId = project.id;
    document.getElementById('videoProjectForm').dataset.activeProjectId = project.id;
    promptReady = true;
    sourceBrief = project.manifest?.source_brief || project.prompt;
    storyPlanRegenerated = false;
    renderStoryPlan(project.manifest?.story_plan || null);
    storyPlanOriginalText = project.manifest?.story_plan_prompt_original || project.prompt;
    setVideoMode(project.mode);
    setVideoProjectTitle(project.title);
    document.getElementById('videoPrompt').value = project.prompt;
    document.getElementById('videoDuration').value = String(project.target_duration);
    document.getElementById('videoAspect').value = project.aspect_ratio;
    document.getElementById('videoFps').value = String(project.frame_rate);
    document.getElementById('videoResolution').value = project.manifest?.resolution || '320p';
    document.getElementById('videoNarration').checked = Boolean(project.manifest?.narration_requested);
    document.getElementById('videoAmbience').checked = Boolean(project.manifest?.ambience_requested);
    document.getElementById('videoSubtitles').checked = true;
    document.getElementById('videoLipSynced').checked = Boolean(project.manifest?.lip_synced_requested);
    const selectedIds = new Set(project.manifest?.character_ids || []);
    const characterSelect = optionalNode('videoCharacterChoices');
    if (characterSelect?.options) for (const option of characterSelect.options) option.selected = selectedIds.has(option.value);
    setButtonLabel(document.getElementById('videoCreateButton'), 'Update project draft');
    setButtonLabel(document.getElementById('videoDraftButton'), 'Update video draft');
    if (promptReady) {
      setVideoPromptPreview(project.prompt);
      document.getElementById('videoUpdatedPromptTab').disabled = false;
      setPane('prompt');
    } else setPane('create');
    document.dispatchEvent(new CustomEvent('tara:video-project-selection-state', { detail: { projectId: project.id } }));
    document.getElementById('videoProjectForm').dataset.dirty = 'false';
    baselinePayload = JSON.stringify(projectPayload());
    setVideoFeedback('videoSaveFeedback', `Editing draft: ${project.title}. Save to update it.`, '');
  }

  function videoProjectNode(project, canGenerate = false) {
    const item = document.createElement('li');
    item.dataset.status = project.status || 'draft';
    const button = document.createElement('button');
    button.type = 'button';
    button.className = 'video-project-select';
    button.dataset.reactVideoProjectSelect = 'true';
    button.dataset.projectId = project.id;
    button.dataset.projectTitle = project.title || 'Untitled project';
    button.dataset.projectMode = project.mode || 'prompt';
    button.dataset.resolution = project.manifest?.resolution || '320p';
    button.dataset.aspectRatio = project.aspect_ratio || '16:9';
    button.dataset.duration = String(project.target_duration || 15);
    button.dataset.projectStatus = project.status || 'draft';
    button.setAttribute('aria-pressed', 'false');
    if (project.status === 'generated') {
      button.disabled = true;
    } else if (project.status === 'generating') {
      button.disabled = true;
    }
    button.addEventListener('tara:video-project-select', () => selectProject(project));
    const remove = document.createElement('button');
    remove.type = 'button';
    remove.className = 'video-project-delete';
    remove.dataset.reactVideoProjectDeleteButton = 'true';
    remove.dataset.projectStatus = project.status || 'draft';
    remove.disabled = project.status === 'generating';
    const deletePrompt = document.createElement('div');
    deletePrompt.className = 'video-project-delete-confirm';
    deletePrompt.dataset.reactVideoProjectDeleteConfirm = 'true';
    deletePrompt.dataset.projectTitle = project.title;
    deletePrompt.dataset.projectId = project.id;
    deletePrompt.dataset.generated = String(project.status === 'generated');
    deletePrompt.hidden = true;
    const generate = document.createElement('button');
    generate.type = 'button';
    generate.className = 'video-project-generate';
    generate.dataset.reactVideoProjectGenerate = 'true';
    generate.dataset.projectId = project.id;
    generate.dataset.jobId = project.active_job_id || '';
    generate.dataset.duration = String(project.target_duration || 15);
    generate.dataset.projectStatus = project.status || 'draft';
    generate.dataset.generationEnabled = String(canGenerate);
    generate.disabled = !canGenerate || project.status !== 'draft' || project.target_duration > 30;
    const cancel = document.createElement('button');
    cancel.type = 'button'; cancel.className = 'video-project-cancel';
    cancel.dataset.reactVideoProjectCancel = 'true';
    cancel.dataset.jobId = project.active_job_id || '';
    cancel.dataset.projectStatus = project.status || 'draft';
    cancel.hidden = true;
    const detail = document.createElement('small');
    detail.dataset.reactVideoProjectStatus = 'true';
    const lastExport = project.manifest?.exports?.at(-1);
    const quality = lastExport?.quality_review;
    detail.dataset.projectStatus = project.status || 'draft';
    detail.dataset.updatedAt = String(project.updated_at || '');
    detail.dataset.exportPath = lastExport?.path || '';
    detail.dataset.quality = JSON.stringify(quality || null);
    item.append(button, remove, generate, cancel, detail);
    if (project.status === 'generated') {
      (project.manifest?.exports || []).forEach((exportItem, exportIndex) => {
        if (exportItem.created_by === 'external') return;
        const subtitleMount = document.createElement('div');
        subtitleMount.dataset.reactVideoProjectSubtitle = 'true';
        subtitleMount.dataset.projectId = project.id;
        subtitleMount.dataset.version = String(exportIndex + 1);
        subtitleMount.dataset.exportIndex = String(exportIndex);
        subtitleMount.dataset.subtitleTrack = exportItem.subtitle_track || 'WEBVTT\n\n';
        subtitleMount.dataset.subtitleScore = Number.isInteger(exportItem.quality_review?.subtitle_score) ? String(exportItem.quality_review.subtitle_score) : '';
        subtitleMount.dataset.subtitlePath = exportItem.subtitle_path || '';
        item.append(subtitleMount);
      });
    }
    if (Array.isArray(quality?.iteration_reviews) && quality.iteration_reviews.length) {
      const historyMount = document.createElement('div');
      historyMount.dataset.reactVideoProjectHistory = 'true';
      historyMount.dataset.reviews = JSON.stringify(quality.iteration_reviews);
      item.append(historyMount);
    }
    item.append(deletePrompt);
    if (project.status === 'generated') {
      const sectionMount = document.createElement('div');
      sectionMount.dataset.reactVideoProjectSectionUpdate = 'true';
      sectionMount.dataset.projectId = project.id;
      sectionMount.dataset.exports = JSON.stringify(project.manifest?.exports || []);
      item.append(sectionMount);
    }
    return item;
  }

  function renderVideoCharacters() {
    const select = optionalNode('videoCharacterChoices');
    if (select) {
      const selected = new Set(selectedCharacterIds());
      select.replaceChildren();
      for (const character of videoCharacters) {
        const option = document.createElement('option');
        option.value = character.id;
        option.textContent = `${character.name} — ${character.description}`;
        option.dataset.videoSpecs = JSON.stringify(character.video_specs || {});
        option.selected = selected.has(character.id);
        select.append(option);
      }
      if (!videoCharacters.length) {
        const option = document.createElement('option');
        option.disabled = true;
        option.textContent = 'No saved configurations; Tara will invent a consistent cast.';
        select.append(option);
      }
    }
    const list = optionalNode('videoCharacterList');
    if (!list) return;
    list.dataset.characters = JSON.stringify(videoCharacters);
    list.dispatchEvent(new CustomEvent('tara:video-character-gallery-update', { detail: { characters: videoCharacters } }));
  }

  function setCharacterView(view) {
    for (const [name, id] of [['gallery','studioCharactersContent'],['details','videoCharacterDetailsContent'],['form','videoCharacterFormContent']]) {
      const panel = optionalNode(id);
      if (panel) panel.hidden = view !== name;
    }
  }

  function showCharacterDetails(character) {
    if (!character) return;
    editingVideoCharacterId = character.id;
    const mount = optionalNode('videoCharacterDetailsMount');
    if (mount) {
      mount.dataset.character = JSON.stringify(character);
      mount.dispatchEvent(new CustomEvent('tara:video-character-display', { detail: { character } }));
    }
    setCharacterView('details');
  }

  function showCharacterForm(character = null) {
    editingVideoCharacterId = character?.id || '';
    const mount = optionalNode('videoCharacterEditorMount');
    mount?.dispatchEvent(new CustomEvent('tara:video-character-editor-setup', { detail: { character } }));
    setCharacterView('form');
  }

  function setCharacterActionFeedback(text) {
    optionalNode('videoCharacterDetailsMount')?.dispatchEvent(new CustomEvent('tara:video-character-feedback', { detail: { text } }));
  }

  function cancelCharacterForm() {
    const character = videoCharacters.find(item => item.id === editingVideoCharacterId);
    if (character) showCharacterDetails(character);
    else { editingVideoCharacterId = ''; setCharacterView('gallery'); }
  }

  async function loadVideoCharacters() {
    try {
      const response = await fetch('/api/video/characters', { cache: 'no-store' });
      const data = await response.json();
      if (!response.ok) throw new Error(data.error || 'Could not load character configurations.');
      videoCharacters = Array.isArray(data.characters) ? data.characters : [];
    } catch {
      videoCharacters = [];
    }
    renderVideoCharacters();
  }

  function showCharacterGallery() {
    editingVideoCharacterId = '';
    setCharacterView('gallery');
    return loadVideoCharacters();
  }

  async function loadVideoProjects() {
    let data;
    if (optionalNode('videoProjectsEmpty')?.dataset.reactVideoProjectLoader === 'true') {
      data = await new Promise((resolve, reject) => document.dispatchEvent(new CustomEvent('tara:video-project-list-load-request', { detail: { resolve, reject } })));
    } else {
      const response = await fetch('/api/video/projects', { cache: 'no-store' });
      data = await response.json();
      if (!response.ok) throw new Error(data.error || 'Could not load video projects.');
    }
    const modelList = document.getElementById('videoModels');
    const projects = document.getElementById('videoProjects');
    const canGenerate = Boolean(data.generation_enabled);
    if (projects.dataset.reactVideoProjectsList === 'true') {
      projects.dispatchEvent(new CustomEvent('tara:video-project-list-render', { detail: { projects: data.projects || [], canGenerate } }));
    } else {
      projects.replaceChildren();
      if (data.projects?.length) for (const project of data.projects) projects.append(videoProjectNode(project, canGenerate));
    }
    const projectStatus = { models: data.models || [], hasProjects: Boolean((data.projects || []).length) };
    for (const mount of [modelList, document.getElementById('videoProjectsEmpty')]) if (mount) mount.dataset.projectStatus = JSON.stringify(projectStatus);
    const CustomEventInFrame = document.defaultView?.CustomEvent;
    if (CustomEventInFrame) document.dispatchEvent(new CustomEventInFrame('tara:video-project-status', { detail: projectStatus }));
  }

  async function saveProject(button = document.getElementById('videoCreateButton')) {
    button.disabled = true; button.setAttribute('aria-busy', 'true'); setButtonLabel(button, 'Saving…');
    setVideoFeedback('videoSaveFeedback', activeProjectId ? 'Updating saved draft on this Mac…' : 'Saving project draft on this Mac…', 'saving');
    const wasUpdate = Boolean(activeProjectId);
    try {
      if (ensureConversation) await ensureConversation(projectPayload());
      const payload = projectPayload();
      const result = wasUpdate
        ? await postJSON('/api/video/projects/update', { ...payload, project_id: activeProjectId })
        : await postJSON('/api/video/projects', payload);
      const conversationId = document.getElementById('videoProjectForm').dataset.conversationId;
      markSavedProject(conversationId);
      document.dispatchEvent(new CustomEvent('tara:video-project-saved', { detail: { title: result.project.title } }));
      await loadVideoProjects();
      resetProjectForm();
      setPane('projects');
      setVideoFeedback('videoSaveFeedback', `${wasUpdate ? 'Draft updated' : 'Draft saved'}: ${result.project.title}. It now appears in Saved projects.`, 'success');
    } catch (error) {
      setVideoFeedback('videoSaveFeedback', `${wasUpdate ? 'Draft was not updated' : 'Draft was not saved'}. ${error.message}`, 'error');
    } finally {
      button.disabled = false; button.removeAttribute('aria-busy');
      setButtonLabel(button, button.id === 'videoDraftButton' ? (activeProjectId ? 'Update video draft' : 'Save video draft') : activeProjectId ? 'Update project draft' : videoMode === 'script' ? 'Save video draft' : 'Generate story plan with Tara');
    }
  }

  async function generatePrompt() {
    if (videoMode !== 'prompt') {
      setVideoFeedback('videoSaveFeedback', 'Choose Story plan from a topic or brief to have Tara generate a prompt.', 'error');
      return;
    }
    const button = document.getElementById('videoCreateButton');
    button.disabled = true; button.setAttribute('aria-busy', 'true'); setButtonLabel(button, 'Writing story plan…');
    setVideoFeedback('videoSaveFeedback', 'Tara is writing the timed story plan and character bible with the selected local model…', 'saving');
    try {
      if (ensureConversation) await ensureConversation(projectPayload());
      const request = projectPayload();
      sourceBrief = request.prompt;
      const result = await postJSON('/api/video/story-plan', request);
      renderStoryPlan(result.story_plan);
      storyPlanOriginalText = result.prompt;
      document.getElementById('videoPrompt').value = result.prompt;
      setVideoPromptPreview(result.prompt);
      promptReady = true;
      storyPlanRegenerated = true;
      markProjectDirty();
      setButtonLabel(document.getElementById('videoDraftButton'), activeProjectId ? 'Update video draft' : 'Save video draft');
      document.getElementById('videoUpdatedPromptTab').disabled = false;
      setPane('prompt');
      setVideoFeedback('videoSaveFeedback', 'Story plan generated. Review it, then save it as a video draft.', 'success');
    } catch (error) {
      setVideoFeedback('videoSaveFeedback', `Prompt was not generated. ${error.message}`, 'error');
    } finally {
      button.disabled = false; button.removeAttribute('aria-busy'); setButtonLabel(button, activeProjectId ? 'Update project draft' : 'Generate story plan with Tara');
    }
  }

  function bind() {
    const projectForm = document.getElementById('videoProjectForm');
    projectForm.dataset.dirty = 'false';
    baselinePayload = JSON.stringify(projectPayload());
    projectForm.addEventListener('input', markProjectDirty);
    projectForm.addEventListener('change', markProjectDirty);
    document.getElementById('videoModeControl').addEventListener('tara:video-mode-request', event => {
      const mode = event.detail?.mode;
      if (mode !== 'script' && mode !== 'prompt') return;
      setVideoMode(mode);
      markProjectDirty();
    });
    const storyPlanActions = optionalNode('videoStoryPlanActionsMount');
    storyPlanActions?.addEventListener('tara:video-draft-prepare', async event => {
      const { resolve, reject } = event.detail || {};
      try {
        setVideoFeedback('videoSaveFeedback', activeProjectId ? 'Updating saved draft on this Mac…' : 'Saving project draft on this Mac…', 'saving');
        const initial = projectPayload();
        if (ensureConversation) await ensureConversation(initial);
        resolve?.({ payload: projectPayload(), projectId: activeProjectId, wasUpdate: Boolean(activeProjectId), conversationId: document.getElementById('videoProjectForm').dataset.conversationId });
      } catch (error) { reject?.(error instanceof Error ? error : new Error(String(error))); }
    });
    storyPlanActions?.addEventListener('tara:video-draft-saved', async event => {
      const { result, wasUpdate, conversationId } = event.detail || {};
      if (!result?.project) return;
      markSavedProject(conversationId || document.getElementById('videoProjectForm').dataset.conversationId);
      document.dispatchEvent(new CustomEvent('tara:video-project-saved', { detail: { title: result.project.title } }));
      await loadVideoProjects();
      resetProjectForm();
      setPane('projects');
      setVideoFeedback('videoSaveFeedback', `${wasUpdate ? 'Draft updated' : 'Draft saved'}: ${result.project.title}. It now appears in Saved projects.`, 'success');
    });
    storyPlanActions?.addEventListener('tara:video-draft-save-failed', event => {
      setVideoFeedback('videoSaveFeedback', `Draft was not saved. ${event.detail?.message || 'Please try again.'}`, 'error');
    });
    storyPlanActions?.addEventListener('tara:video-story-plan-prepare', async event => {
      const { resolve, reject } = event.detail || {};
      try {
        if (videoMode !== 'prompt') throw new Error('Choose Story plan from a topic or brief to have Tara generate a prompt.');
        const initial = projectPayload();
        if (ensureConversation) await ensureConversation(initial);
        const request = projectPayload();
        sourceBrief = request.prompt;
        const button = document.getElementById('videoCreateButton');
        button.disabled = true;
        button.setAttribute('aria-busy', 'true');
        setButtonLabel(button, 'Writing story plan…');
        setVideoFeedback('videoSaveFeedback', 'Tara is writing the timed story plan and character bible with the selected local model…', 'saving');
        resolve?.(request);
      } catch (error) { reject?.(error instanceof Error ? error : new Error(String(error))); }
    });
    storyPlanActions?.addEventListener('tara:video-story-plan-generated', event => {
      const result = event.detail || {};
      renderStoryPlan(result.story_plan);
      storyPlanOriginalText = result.prompt;
      document.getElementById('videoPrompt').value = result.prompt;
      setVideoPromptPreview(result.prompt);
      promptReady = true;
      storyPlanRegenerated = true;
      markProjectDirty();
      setButtonLabel(document.getElementById('videoDraftButton'), activeProjectId ? 'Update video draft' : 'Save video draft');
      document.getElementById('videoUpdatedPromptTab').disabled = false;
      setPane('prompt');
      setVideoFeedback('videoSaveFeedback', 'Story plan generated. Review it, then save it as a video draft.', 'success');
      const button = document.getElementById('videoCreateButton');
      button.disabled = false;
      button.removeAttribute('aria-busy');
      setButtonLabel(button, activeProjectId ? 'Update project draft' : 'Generate story plan with Tara');
    });
    storyPlanActions?.addEventListener('tara:video-story-plan-failed', event => {
      setVideoFeedback('videoSaveFeedback', `Prompt was not generated. ${event.detail?.message || 'Please try again.'}`, 'error');
      const button = document.getElementById('videoCreateButton');
      button.disabled = false;
      button.removeAttribute('aria-busy');
      setButtonLabel(button, activeProjectId ? 'Update project draft' : 'Generate story plan with Tara');
    });
    const previewMount = optionalNode('videoPromptPreviewMount');
    previewMount?.addEventListener('tara:video-prompt-preview-change', event => {
      const value = String(event.detail?.value || '');
      document.getElementById('videoPrompt').value = value;
      markProjectDirty();
      setVideoPromptPreview(value);
    });
    document.addEventListener('tara:open-video-studio', async event => {
      const view = ['settings', 'library'].includes(event.detail?.view) ? event.detail.view : 'project';
      const conversationId = String(event.detail?.conversationId || '');
      if (view === 'project') {
        const projectForm = document.getElementById('videoProjectForm');
        if (projectForm.dataset.conversationId !== conversationId) {
          resetProjectForm();
          projectForm.dataset.conversationId = conversationId;
          projectForm.dataset.localDraft = conversationId.startsWith('local-') ? 'true' : 'false';
        }
      }
      setPane(view === 'settings' ? 'setup' : view === 'library' ? 'library' : 'create');
      document.getElementById('videoContent').scrollTop = 0;
      setVideoFeedback('videoSaveFeedback', 'Loading saved projects…', 'saving');
      setVideoFeedback('videoSettingsFeedback', '', '');
      try {
        if (optionalNode('videoDestination')?.dataset.reactVideoDestination !== 'true') {
          const response = await fetch('/api/settings', { cache: 'no-store' });
          const settings = await response.json();
          if (!response.ok) throw new Error(settings.error || 'Could not load Tara settings.');
          const output = settings.output_directories?.videos || 'No video export folder is configured in Settings → Save locations.';
          const destination = document.getElementById('videoDestination');
          const destinationText = `Final exports destination: ${output}`;
          destination.dataset.destinationText = destinationText;
          destination.dispatchEvent(new CustomEvent('tara:video-destination-state', { detail: { text: destinationText } }));
          const localSettingsMount = optionalNode('videoSetupContentMount');
          localSettingsMount?.dispatchEvent(new CustomEvent('tara:video-local-settings-state', { detail: { working_directory: settings.video_working_directory || '', ltx_model_path: settings.ltx_model_path || '', ltx_terms_acknowledged: Boolean(settings.ltx_terms_acknowledged) } }));
        }
        if (optionalNode('videoCharacterChoiceControl')?.dataset.reactVideoCharacterChoices !== 'true') await loadVideoCharacters();
        await loadVideoProjects();
        if (view === 'project' && document.getElementById('videoProjectForm').dataset.conversationId === conversationId) {
          const conversationTitle = String(event.detail?.conversationTitle || 'Video Project');
          if (!restoreDraft(conversationId) && !conversationId.startsWith('local-')) setVideoProjectTitle(conversationTitle);
        }
        setVideoFeedback('videoSaveFeedback', '', '');
      } catch (error) { setVideoFeedback('videoSaveFeedback', `Could not load video projects. ${error.message}`, 'error'); }
    });
    document.getElementById('videoProjectForm').addEventListener('submit', async event => {
      event.preventDefault();
      if (optionalNode('videoProjectSubmitBridgeMount')?.dataset.reactVideoProjectSubmit === 'true') return;
      if (activeProjectId || videoMode === 'script') await saveProject();
      else await generatePrompt();
    });
    const setupContent = optionalNode('videoSetupContentMount');
    document.addEventListener('tara:video-project-deleted', async event => {
      const { id, title, generated, deletedMediaFiles = [], keptMediaFiles = 0 } = event.detail || {};
      if (activeProjectId === id) resetProjectForm();
      await loadVideoProjects();
      const removedCount = deletedMediaFiles.length;
      const message = `${generated ? 'Project' : 'Draft'} deleted: ${title}.${removedCount ? ` Removed ${removedCount} associated media file${removedCount === 1 ? '' : 's'}.` : ''}${keptMediaFiles ? ` ${keptMediaFiles} unmanaged or unavailable file${keptMediaFiles === 1 ? ' was' : 's were'} kept.` : ''}`;
      setVideoFeedback('videoSaveFeedback', message, 'success');
    });
    document.addEventListener('tara:video-projects-refresh-request', async () => {
      await loadVideoProjects();
      setPane('projects');
    });
    document.addEventListener('tara:video-settings-refresh-request', () => loadVideoProjects().catch(error => setVideoFeedback('videoSettingsFeedback', `Settings saved, but video models could not refresh. ${error.message}`, 'error')));
    document.addEventListener('tara:video-character-list-refresh-request', () => {
      if (optionalNode('videoCharacterChoiceControl')?.dataset.reactVideoCharacterChoices === 'true') return;
      loadVideoCharacters().catch(error => setCharacterActionFeedback(`Character list could not refresh. ${error.message}`));
    });
  }

  return { bind, loadVideoProjects, loadVideoCharacters, showCharacterGallery, showCharacterForm, cancelCharacterForm, setVideoMode, setVideoFeedback, videoProjectNode, resetProjectForm, restoreDraft, setPane, hasUnsavedDraft, hasSavedProject, hasUnsavedChanges, stashDraft, unsavedDraftTitles, listUnsavedDrafts, discardDraft, forgetConversation };
});
