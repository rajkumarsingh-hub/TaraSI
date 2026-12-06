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
    videoMode = payload.mode === 'prompt' ? 'prompt' : 'script';
    sourceBrief = String(payload.source_brief || '');
    storyPlan = payload.story_plan || null;
    storyPlanOriginalText = String(payload.story_plan_prompt_original || '');
    storyPlanRegenerated = Boolean(payload.refresh_story_plan);
    promptReady = Boolean(storyPlan);
    renderStoryPlan(storyPlan);
    setVideoMode(videoMode);
    document.getElementById('videoTitle').value = String(payload.title || '');
    document.getElementById('videoPrompt').value = String(payload.prompt || '');
    document.getElementById('videoDuration').value = String(payload.target_duration || '15');
    document.getElementById('videoAspect').value = String(payload.aspect_ratio || '16:9');
    document.getElementById('videoFps').value = String(payload.frame_rate || '24');
    document.getElementById('videoResolution').value = String(payload.resolution || '320p');
    document.getElementById('videoNarration').checked = Boolean(payload.narration);
    document.getElementById('videoAmbience').checked = Boolean(payload.ambience);
    document.getElementById('videoSubtitles').checked = true;
    document.getElementById('videoLipSynced').checked = Boolean(payload.lip_synced);
    document.getElementById('videoPromptPreview').value = String(payload.prompt || '');
    document.getElementById('videoCreateButton').textContent = videoMode === 'script' ? 'Save video draft' : 'Generate story plan with Tara';
    document.getElementById('videoDraftButton').textContent = 'Save video draft';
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

  function selectedCharacterIds() {
    const select = optionalNode('videoCharacterChoices');
    return select?.options ? Array.from(select.options).filter(option => option.selected).map(option => option.value) : [];
  }

  function renderStoryPlan(plan) {
    storyPlan = plan || null;
    const list = optionalNode('videoStoryboard');
    const characterList = optionalNode('videoCharacterBible');
    if (list) list.replaceChildren();
    if (characterList) characterList.replaceChildren();
    for (const character of storyPlan?.characters || []) {
      if (!characterList) break;
      const row = document.createElement('li');
      const name = document.createElement('strong'); name.textContent = character.name;
      const identity = document.createElement('span'); identity.textContent = ` — ${character.visual_identity}`;
      row.append(name, identity);
      if (character.dialogue_style) { const style = document.createElement('p'); style.textContent = `Dialogue style: ${character.dialogue_style}`; row.append(style); }
      characterList.append(row);
    }
    if (!list) return;
    for (const shot of storyPlan?.shots || []) {
      const row = document.createElement('li');
      const heading = document.createElement('strong');
      heading.textContent = `${Number(shot.start_seconds).toFixed(2)}–${Number(shot.end_seconds).toFixed(2)}s · ${shot.scene_title}`;
      const action = document.createElement('p'); action.textContent = shot.action;
      const direction = document.createElement('small');
      const staging = document.createElement('p'); staging.textContent = `Staging: ${shot.staging}`;
      direction.textContent = `Characters: ${(shot.characters || []).join(', ') || 'none'} · Camera: ${shot.camera} · Lighting: ${shot.lighting}`;
      row.append(heading, action, staging, direction);
      for (const line of shot.dialogue || []) {
        const dialogue = document.createElement('p');
        dialogue.textContent = `${Number(line.time_seconds).toFixed(2)}s ${line.speaker}: “${line.text}”${line.delivery ? ` (${line.delivery})` : ''}`;
        row.append(dialogue);
      }
      list.append(row);
    }
    const note = optionalNode('videoStoryboardEditNote');
    if (note) note.textContent = storyPlan ? 'Saved separately as scenes, timed shots, character references, and dialogue records.' : '';
  }

  const panes = {
    create: ['videoCreateTab', 'videoCreatePanel'],
    prompt: ['videoUpdatedPromptTab', 'videoUpdatedPromptPanel'],
    projects: ['videoProjectsTab', 'videoProjectsPanel'],
    setup: ['videoSetupTab', 'videoSetupPanel'],
  };

  function setPane(name) {
    const libraryPanel = optionalNode('studioLibraryPanel');
    const workspaceTitle = optionalNode('workspaceTitle');
    const workspaceSubtitle = optionalNode('workspaceSubtitle');
    const paneTitles = { create: 'Create', prompt: 'Story plan', projects: 'Saved projects', setup: 'Local Setup' };
    const paneSubtitles = { create: 'Plan scenes and create a video', prompt: 'Review and refine the generated story plan', projects: 'Continue or update a saved video project', setup: 'Configure local video generation' };
    if (name === 'library') {
      activePane = name;
      for (const [tabId, panelId] of Object.values(panes)) {
        document.getElementById(tabId).setAttribute('aria-selected', 'false');
        document.getElementById(panelId).hidden = true;
      }
      if (libraryPanel) libraryPanel.hidden = false;
      const section = document.querySelector('#videoSidebarContent [data-studio-section][aria-current="page"]')?.dataset.studioSection || 'images';
      const sectionTitles = { images: 'Images', videos: 'Videos', characters: 'Characters', bin: 'Temporary Bin' };
      if (workspaceTitle) workspaceTitle.textContent = `Video Studio - ${sectionTitles[section] || 'Images'}`;
      if (workspaceSubtitle) workspaceSubtitle.textContent = section === 'bin' ? 'Restore or permanently remove studio items' : `Manage ${sectionTitles[section]?.toLowerCase() || 'images'} in the studio library`;
      document.getElementById('videoContent').scrollTop = 0;
      return;
    }
    if (!panes[name]) return;
    activePane = name;
    if (workspaceTitle) workspaceTitle.textContent = `Video Studio - ${paneTitles[name] || 'Create'}`;
    if (workspaceSubtitle) workspaceSubtitle.textContent = paneSubtitles[name] || paneSubtitles.create;
    if (libraryPanel) libraryPanel.hidden = true;
    const studioSettingsButton = optionalNode('videoSidebarStudio');
    if (studioSettingsButton) studioSettingsButton.setAttribute('aria-current', name === 'setup' ? 'page' : 'false');
    for (const id of ['studioSidebarImages','studioSidebarVideos','studioSidebarCharacters']) {
      const button = optionalNode(id);
      if (button) button.setAttribute('aria-current', 'false');
    }
    for (const [pane, [tabId, panelId]] of Object.entries(panes)) {
      document.getElementById(tabId).setAttribute('aria-selected', String(pane === name));
      document.getElementById(panelId).hidden = pane !== name;
    }
    document.getElementById('videoContent').scrollTop = 0;
  }

  function setVideoFeedback(id, message, state = '') {
    const node = document.getElementById(id);
    node.textContent = message;
    if (state) node.dataset.state = state;
    else delete node.dataset.state;
  }

  function setVideoMode(mode) {
    videoMode = mode;
    document.getElementById('videoScriptMode').setAttribute('aria-pressed', String(mode === 'script'));
    document.getElementById('videoPromptMode').setAttribute('aria-pressed', String(mode === 'prompt'));
    document.getElementById('videoPromptLabel').firstChild.textContent = mode === 'script' ? 'Script or complete video prompt' : 'Topic or short brief';
    document.getElementById('videoPrompt').placeholder = mode === 'script' ? 'Paste your complete script or video prompt…' : 'Describe the story topic or visual brief…';
    document.getElementById('videoCreateButton').textContent = activeProjectId ? 'Update project draft' : mode === 'script' ? 'Save video draft' : 'Generate story plan with Tara';
    const hint = optionalNode('videoModeHint');
    if (hint) hint.textContent = mode === 'script'
      ? 'Script to video saves your supplied prompt as written. Tara will not rewrite it. LTX‑2.3 renders silent video; LTX‑2.5 can generate synchronized audio with the video when selected.'
      : 'Story plan from a topic or brief asks Tara to write a timed storyboard, dialogue, and generation prompt for you to review. LTX‑2.3 renders silent video; LTX‑2.5 can generate synchronized audio with the video when selected.';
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
    projectForm.dataset.conversationId = '';
    renderStoryPlan(null);
    setVideoMode('script');
    document.getElementById('videoTitle').value = '';
    document.getElementById('videoPrompt').value = '';
    document.getElementById('videoDuration').value = '15';
    document.getElementById('videoAspect').value = '16:9';
    document.getElementById('videoFps').value = '24';
    document.getElementById('videoResolution').value = '320p';
    document.getElementById('videoNarration').checked = false;
    document.getElementById('videoAmbience').checked = false;
    document.getElementById('videoSubtitles').checked = true;
    document.getElementById('videoLipSynced').checked = false;
    document.getElementById('videoCreateButton').textContent = videoMode === 'script' ? 'Save video draft' : 'Generate story plan with Tara';
    document.getElementById('videoUpdatedPromptTab').disabled = true;
    document.getElementById('videoPromptPreview').value = '';
    const characterSelect = optionalNode('videoCharacterChoices');
    if (characterSelect?.options) for (const option of characterSelect.options) option.selected = false;
    setPane('create');
    for (const row of document.getElementById('videoProjects').children) row.classList.remove('is-selected');
    baselinePayload = JSON.stringify(projectPayload());
  }

  function projectPayload() {
    return {
      mode: videoMode,
      title: document.getElementById('videoTitle').value,
      prompt: document.getElementById('videoPrompt').value,
      source_brief: sourceBrief,
      story_plan: storyPlan,
      story_plan_prompt_original: storyPlanOriginalText,
      story_plan_text_edited: Boolean(storyPlan && document.getElementById('videoPrompt').value !== storyPlanOriginalText),
      refresh_story_plan: storyPlanRegenerated,
      refresh_character_snapshots: storyPlanRegenerated,
      target_duration: document.getElementById('videoDuration').value,
      aspect_ratio: document.getElementById('videoAspect').value,
      frame_rate: document.getElementById('videoFps').value,
      resolution: document.getElementById('videoResolution').value,
      narration: document.getElementById('videoNarration').checked,
      ambience: document.getElementById('videoAmbience').checked,
      subtitles: true,
      lip_synced: document.getElementById('videoLipSynced').checked,
      character_ids: selectedCharacterIds(),
    };
  }

  function selectProject(project, row) {
    activeProjectId = project.id;
    promptReady = true;
    sourceBrief = project.manifest?.source_brief || project.prompt;
    storyPlanRegenerated = false;
    renderStoryPlan(project.manifest?.story_plan || null);
    storyPlanOriginalText = project.manifest?.story_plan_prompt_original || project.prompt;
    setVideoMode(project.mode);
    document.getElementById('videoTitle').value = project.title;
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
    document.getElementById('videoCreateButton').textContent = 'Update project draft';
    document.getElementById('videoDraftButton').textContent = 'Update video draft';
    if (promptReady) {
      document.getElementById('videoPromptPreview').value = project.prompt;
      document.getElementById('videoUpdatedPromptTab').disabled = false;
      setPane('prompt');
    } else setPane('create');
    for (const item of document.getElementById('videoProjects').children) item.classList.remove('is-selected');
    row.classList.add('is-selected');
    row.children[0].setAttribute('aria-pressed', 'true');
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
    button.textContent = `${project.title} · ${project.mode === 'script' ? 'Script to video' : 'Video prompt'} · ${project.manifest?.resolution || '320p'} · ${project.aspect_ratio} · ${project.target_duration}s`;
    button.setAttribute('aria-pressed', 'false');
    if (project.status === 'generated') {
      button.disabled = true;
      button.textContent += ' · Generated';
    } else if (project.status === 'generating') {
      button.disabled = true;
      button.textContent += ' · Generating video';
    } else button.addEventListener('click', () => selectProject(project, item));
    const remove = document.createElement('button');
    remove.type = 'button';
    remove.className = 'video-project-delete';
    remove.textContent = project.status === 'generated' ? 'Delete project' : 'Delete draft';
    remove.disabled = project.status === 'generating';
    const deletePrompt = document.createElement('div'); deletePrompt.className = 'video-project-delete-confirm'; deletePrompt.hidden = true;
    const deleteMessage = document.createElement('strong'); deleteMessage.textContent = `Delete the saved ${project.status === 'generated' ? 'project' : 'draft'} “${project.title}”?`;
    const deleteMediaLabel = document.createElement('label');
    const deleteMedia = document.createElement('input'); deleteMedia.type = 'checkbox'; deleteMedia.checked = false;
    const deleteMediaText = document.createElement('span'); deleteMediaText.textContent = 'Also delete associated media files listed in this project';
    deleteMediaLabel.append(deleteMedia, deleteMediaText);
    const cancelDelete = document.createElement('button'); cancelDelete.type='button'; cancelDelete.className='video-project-delete-cancel'; cancelDelete.textContent='Cancel';
    const confirmDelete = document.createElement('button'); confirmDelete.type='button'; confirmDelete.className='video-project-delete-confirm-button'; confirmDelete.textContent=project.status === 'generated' ? 'Delete project' : 'Delete draft';
    cancelDelete.addEventListener('click', event => { event.preventDefault(); event.stopPropagation(); deletePrompt.hidden = true; deleteMedia.checked = false; });
    confirmDelete.addEventListener('click', async event => {
      event.preventDefault(); event.stopPropagation(); confirmDelete.disabled = true; remove.disabled = true;
      try {
        const response = await fetch(`/api/video/projects/${encodeURIComponent(project.id)}`, {
          method: 'DELETE', headers: {'Content-Type':'application/json'}, body: JSON.stringify({delete_media_files: deleteMedia.checked}),
        });
        const result = await response.json();
        if (!response.ok) throw new Error(result.error || 'Could not delete this project.');
        if (activeProjectId === project.id) resetProjectForm();
        await loadVideoProjects();
        const removedCount=(result.deleted_media_files||[]).length;
        const keptCount=(result.kept_media_files||[]).length+(result.failed_media_files||[]).length;
        const message=`${project.status === 'generated' ? 'Project' : 'Draft'} deleted: ${project.title}.${removedCount?` Removed ${removedCount} associated media file${removedCount===1?'':'s'}.`:''}${keptCount?` ${keptCount} unmanaged or unavailable file${keptCount===1?' was':'s were'} kept.`:''}`;
        setVideoFeedback('videoSaveFeedback', message, 'success');
      } catch (error) {
        setVideoFeedback('videoSaveFeedback', `Project was not deleted. ${error.message}`, 'error');
        remove.disabled = false; confirmDelete.disabled = false;
      }
    });
    deletePrompt.append(deleteMessage, deleteMediaLabel, cancelDelete, confirmDelete);
    remove.addEventListener('click', async event => {
      event.preventDefault();
      event.stopPropagation();
      deleteMedia.checked = false;
      deletePrompt.hidden = false;
    });
    const generate = document.createElement('button');
    generate.type = 'button';
    generate.className = 'video-project-generate';
    const generateLabel = project.target_duration > 30 ? 'Edit to ≤30s to generate' : 'Generate video';
    generate.textContent = project.status === 'generating' ? 'Generating…' : project.status === 'generated' ? 'Video generated' : generateLabel;
    generate.disabled = !canGenerate || project.status !== 'draft' || project.target_duration > 30;
    generate.title = !canGenerate ? 'Review Local setup and accept both model terms to enable generation.' : project.target_duration > 30 ? 'This phase supports validation clips of up to 30 seconds.' : '';
    const cancel = document.createElement('button');
    cancel.type = 'button'; cancel.className = 'video-project-cancel'; cancel.textContent = 'Cancel generation';
    let activeVideoJobId = project.active_job_id || '';
    cancel.hidden = project.status !== 'generating' || !activeVideoJobId;
    cancel.addEventListener('click', async event => {
      event.preventDefault(); event.stopPropagation();
      if (!activeVideoJobId) return;
      cancel.disabled = true; cancel.textContent = 'Cancelling…';
      detail.textContent = 'Cancellation requested. Tara is stopping the local process…';
      try {
        await postJSON(`/api/video/jobs/${encodeURIComponent(activeVideoJobId)}/cancel`, {});
        await pollVideoJob(activeVideoJobId, detail, () => {}, () => { cancel.hidden = true; cancel.textContent = 'Cancel generation'; cancel.disabled = false; });
      } catch (error) {
        detail.textContent = `Could not cancel generation. ${error.message}`;
        cancel.disabled = false; cancel.textContent = 'Cancel generation';
      }
    });
    generate.addEventListener('click', async event => {
      event.preventDefault(); event.stopPropagation(); generate.disabled = true; generate.textContent = 'Generating…';
      const restoreButton = () => { generate.disabled = false; generate.textContent = generateLabel; cancel.hidden = true; };
      try {
        const result = await postJSON('/api/video/generate', { project_id: project.id });
        activeVideoJobId = result.job_id; cancel.hidden = false; cancel.disabled = false;
        detail.textContent = 'Starting local video generation…';
        await pollVideoJob(result.job_id, detail, restoreButton, () => { cancel.hidden = true; });
      } catch (error) {
        detail.textContent = `Generation could not start. ${error.message}`;
        restoreButton();
      }
    });
    const detail = document.createElement('small');
    const label = project.status === 'generating' ? 'Generating video' : project.status === 'generated' ? 'Generated video' : 'Draft';
    const lastExport = project.manifest?.exports?.at(-1);
    const quality = lastExport?.quality_review;
    const weakestTransition = quality?.transitions?.reduce((weakest, transition) => !weakest || transition.score < weakest.score ? transition : weakest, null);
    const dimensionScores = Number.isInteger(weakestTransition?.character_score) && Number.isInteger(weakestTransition?.background_score)
      ? `, character ${weakestTransition.character_score}, background ${weakestTransition.background_score}` : '';
    const scoreLabel = Number.isInteger(quality?.score) ? ` · ${quality.score}/100 (threshold ${quality.approval_percent ?? 95}%${dimensionScores})` : '';
    const promptMatchLabel = Number.isInteger(quality?.prompt_match_score)
      ? ` · prompt match ${quality.prompt_match_score}% (required ${quality.prompt_match_threshold ?? 98}%; model estimate)` : '';
    const trackScoreLabel = `${Number.isInteger(quality?.audio_score) ? ` · audio ${quality.audio_score}/100` : ''}${Number.isInteger(quality?.subtitle_score) ? ` · subtitles ${quality.subtitle_score}/100` : ''}`;
    const qualityLabel = quality?.status === 'passed' ? ` · Frame review passed${scoreLabel} (${quality.transitions_checked} transitions)`
      : quality?.status === 'repaired' ? ` · Frame review passed after ${quality.repair_attempts}/${quality.max_iterations ?? 3} retake iteration(s)${scoreLabel}`
        : quality?.status === 'attention' ? ` · Frame review needs attention${scoreLabel}`
          : quality?.status === 'unavailable' ? ' · Frame review unavailable' : '';
    detail.textContent = `${label} · saved locally · ${new Date(project.updated_at * 1000).toLocaleString()}${lastExport?.path ? ` · ${lastExport.path}` : ''}${qualityLabel}${promptMatchLabel}${trackScoreLabel}`;
    if (quality?.audio_review?.method) detail.title = `Audio review: ${quality.audio_review.method}`;
    item.append(button, remove, generate, cancel, detail);
    if (project.status === 'generated') {
      (project.manifest?.exports || []).forEach((exportItem, exportIndex) => {
        if (exportItem.created_by === 'external') return;
        const subtitlePanel = document.createElement('details'); subtitlePanel.className = 'video-subtitle-editor';
        const summary = document.createElement('summary'); summary.textContent = `Version ${exportIndex + 1} · Subtitle track${Number.isInteger(exportItem.quality_review?.subtitle_score) ? ` · ${exportItem.quality_review.subtitle_score}/100` : ''}`;
        const track = document.createElement('textarea'); track.rows = 8; track.maxLength = 20000; track.spellcheck = true;
        track.setAttribute('aria-label', `Version ${exportIndex + 1} WebVTT subtitle track`);
        track.value = exportItem.subtitle_track || 'WEBVTT\n\n';
        const saveTrack = document.createElement('button'); saveTrack.type = 'button'; saveTrack.className = 'video-secondary'; saveTrack.textContent = 'Save subtitle track';
        const trackStatus = document.createElement('small'); trackStatus.textContent = exportItem.subtitle_path ? `Selectable subtitle track embedded in MP4: ${exportItem.subtitle_path}` : 'Edit WebVTT cues here. Saving embeds the selectable track in the MP4.';
        saveTrack.addEventListener('click', async () => {
          saveTrack.disabled = true; trackStatus.textContent = 'Saving subtitle track…';
          try {
            const result = await postJSON('/api/video/subtitles', {project_id: project.id, export_index: exportIndex, content: track.value});
            track.value = result.export.subtitle_track;
            const score = result.export.quality_review?.subtitle_score;
            summary.textContent = `Version ${exportIndex + 1} · Subtitle track${Number.isInteger(score) ? ` · ${score}/100` : ''}`;
            trackStatus.textContent = `Saved selectable track inside MP4: ${result.export.subtitle_path}`;
          } catch (error) { trackStatus.textContent = `Subtitle track was not saved. ${error.message}`; }
          finally { saveTrack.disabled = false; }
        });
        subtitlePanel.append(summary, track, saveTrack, trackStatus); item.append(subtitlePanel);
      });
    }
    if (Array.isArray(quality?.iteration_reviews) && quality.iteration_reviews.length) {
      const history = document.createElement('details');
      const historySummary = document.createElement('summary');
      historySummary.textContent = `Frame review history (${quality.iteration_reviews.length} review passes)`;
      const historyText = document.createElement('pre');
      historyText.style.whiteSpace = 'pre-wrap';
      historyText.style.maxHeight = '360px';
      historyText.style.overflow = 'auto';
      historyText.textContent = quality.iteration_reviews.map((review) => {
        const label = review.assembled ? `Retake ${review.iteration} assembled` : review.iteration === 0 ? 'Initial render' : `Retake ${review.iteration} candidate`;
        const lines = [`${label}: continuity ${review.score ?? review.candidate_score ?? '—'}/100; prompt match ${review.prompt_match_score ?? review.candidate_prompt_match_score ?? '—'}% (required 98%)`];
        for (const transition of review.transition_scores || []) {
          lines.push(`  Frames ${transition.frame}–${Number(transition.frame) + 1}: continuity ${transition.score ?? '—'}, character ${transition.character_score ?? '—'}, background ${transition.background_score ?? '—'}, prompt match ${transition.prompt_match_score ?? '—'}%${transition.evidence ? ` — ${transition.evidence}` : ''}`);
        }
        return lines.join('\n');
      }).join('\n\n');
      history.append(historySummary, historyText);
      item.append(history);
    }
    item.append(deletePrompt);
    if (project.status === 'generated' && project.manifest?.exports?.some(exportItem => exportItem.created_by !== 'external')) {
      const updatePanel = document.createElement('div'); updatePanel.className = 'video-section-update';
      const heading = document.createElement('strong'); heading.textContent = 'Update a section';
      const version = document.createElement('select'); version.setAttribute('aria-label', 'Tara-generated video version');
      project.manifest.exports.forEach((exportItem, index) => { if (exportItem.created_by !== 'external') { const option=document.createElement('option'); option.value=String(index); option.textContent=`Version ${index + 1}`; version.append(option); } });
      const start = document.createElement('input'); start.type='number'; start.min='0'; start.step='0.1'; start.value='0'; start.setAttribute('aria-label','Section start in seconds');
      const end = document.createElement('input'); end.type='number'; end.min='0.1'; end.max='5'; end.step='0.1'; end.value='2'; end.setAttribute('aria-label','Section end in seconds');
      const prompt = document.createElement('textarea'); prompt.maxLength=4000; prompt.placeholder='Describe the change; Tara will write a timed shot and dialogue plan'; prompt.setAttribute('aria-label','Replacement section brief and generated story plan');
      let sectionStoryPlan = null;
      let sectionPlanPrompt = '';
      const planSection = document.createElement('button'); planSection.type='button'; planSection.className='video-secondary'; planSection.textContent='Generate section timeline and dialogue with Tara';
      const update = document.createElement('button'); update.type='button'; update.className='video-project-update-section'; update.textContent='Update selected section';
      update.disabled=true;
      const cancelUpdate = document.createElement('button'); cancelUpdate.type='button'; cancelUpdate.className='video-project-cancel'; cancelUpdate.textContent='Cancel section update'; cancelUpdate.hidden=true;
      const status = document.createElement('small'); status.textContent='Creates a new version and preserves the original. Select a section up to 5 seconds.';
      let activeUpdateJobId = '';
      cancelUpdate.addEventListener('click', async event => {
        event.preventDefault(); event.stopPropagation();
        if (!activeUpdateJobId) return;
        cancelUpdate.disabled=true; cancelUpdate.textContent='Cancelling…';
        status.textContent='Cancellation requested. Tara is stopping the section update…';
        try {
          await postJSON(`/api/video/jobs/${encodeURIComponent(activeUpdateJobId)}/cancel`, {});
          await pollVideoJob(activeUpdateJobId, status, () => {}, () => { cancelUpdate.hidden=true; cancelUpdate.disabled=false; cancelUpdate.textContent='Cancel section update'; update.disabled=false; });
        } catch(error) {
          status.textContent=`Could not cancel section update. ${error.message}`;
          cancelUpdate.disabled=false; cancelUpdate.textContent='Cancel section update';
        }
      });
      planSection.addEventListener('click', async event => {
        event.preventDefault(); event.stopPropagation(); planSection.disabled=true; status.textContent='Tara is creating a timed section plan with dialogue and the saved character designs…';
        try {
          const result=await postJSON('/api/video/segments/prompt',{project_id:project.id,export_index:Number(version.value),start:start.value,end:end.value,prompt:prompt.value});
          sectionStoryPlan=result.story_plan;
          sectionPlanPrompt=result.prompt;
          prompt.value=result.prompt;
          update.disabled=false;
          status.textContent='Tara’s section plan is ready. Review it, then update the selected section.';
        } catch(error) { status.textContent=`Tara could not generate the section plan. ${error.message}`; }
        finally { planSection.disabled=false; }
      });
      for (const field of [version,start,end]) field.addEventListener('change', () => {
        update.disabled=true;
        sectionStoryPlan=null;
        sectionPlanPrompt='';
        status.textContent='Generate a new section plan for the selected version and time range.';
      });
      update.addEventListener('click', async event => {
        event.preventDefault(); event.stopPropagation(); update.disabled=true; status.textContent='Preparing the selected section…';
        try { const result=await postJSON('/api/video/segments/update',{project_id:project.id,export_index:Number(version.value),start:start.value,end:end.value,prompt:prompt.value,story_plan:sectionStoryPlan,story_plan_text_edited:prompt.value!==sectionPlanPrompt}); activeUpdateJobId=result.job_id; cancelUpdate.hidden=false; cancelUpdate.disabled=false; await pollVideoJob(result.job_id,status,()=>{update.disabled=false;cancelUpdate.hidden=true;}); }
        catch(error) { status.textContent=`Section update could not start. ${error.message}`; update.disabled=false; }
      });
      updatePanel.append(heading,version,start,end,prompt,planSection,update,cancelUpdate,status); item.append(updatePanel);
    }
    return item;
  }

  async function pollVideoJob(jobId, detail, onFailure = () => {}, onCancelled = () => {}) {
    let response, job;
    try {
      response = await fetch(`/api/video/jobs/${encodeURIComponent(jobId)}`, { cache: 'no-store' });
      job = await response.json();
      if (!response.ok) throw new Error(job.error || 'Could not read video job status.');
    } catch (error) {
      detail.textContent = `Generation status unavailable. ${error.message} Retrying…`;
      setTimeoutImpl(() => pollVideoJob(jobId, detail, onFailure, onCancelled), 1500);
      return;
    }
    detail.textContent = job.status === 'complete' ? `Video saved: ${job.output_path}` : job.progress || 'Generating video locally…';
    if (job.status === 'complete') {
      setVideoFeedback('videoSaveFeedback', `Video generated: ${job.output_path}`, 'success');
      await loadVideoProjects(); setPane('projects'); return;
    }
    if (job.status === 'failed') {
      detail.textContent = `Generation failed. ${job.progress || 'LTX-2.3 generation failed.'}`;
      onFailure();
      return;
    }
    if (job.status === 'cancelled') {
      detail.textContent = job.progress || 'Video generation cancelled; the draft is still saved.';
      setVideoFeedback('videoSaveFeedback', detail.textContent, 'success');
      onCancelled();
      await loadVideoProjects(); setPane('projects'); return;
    }
    setTimeoutImpl(() => pollVideoJob(jobId, detail, onFailure, onCancelled), 1500);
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
    const add = optionalNode('videoCharacterAdd');
    list.replaceChildren();
    if (add) list.append(add);
    const empty = optionalNode('videoCharacterEmpty');
    if (empty) empty.hidden = videoCharacters.length > 0;
    for (const character of videoCharacters) {
      const wrapper = document.createElement('div'); wrapper.className = 'studio-character-card-wrap';
      const card = document.createElement('button');
      card.type = 'button'; card.className = 'studio-character-card';
      card.setAttribute('aria-label', `View ${character.name} character details`);
      const name = document.createElement('strong'); name.textContent = character.name;
      const description = document.createElement('small'); description.textContent = character.description;
      card.append(name, description);
      card.addEventListener('click', () => showCharacterDetails(character));
      const menu = document.createElement('details'); menu.className = 'studio-card-menu';
      const trigger = document.createElement('summary'); trigger.textContent = '⋮'; trigger.title = 'More actions'; trigger.setAttribute('aria-label', `More actions for ${character.name}`); menu.append(trigger);
      const actions = document.createElement('div'); actions.className = 'studio-media-actions';
      const rename = document.createElement('button'); rename.type = 'button'; rename.textContent = 'Rename'; rename.addEventListener('click', event => { event.stopPropagation(); showCharacterForm(character); menu.open = false; }); actions.append(rename);
      const download = document.createElement('button'); download.type = 'button'; download.textContent = 'Download'; download.addEventListener('click', event => { event.stopPropagation(); downloadCharacter(character); }); actions.append(download);
      const move = document.createElement('button'); move.type = 'button'; move.textContent = 'Move to Bin'; move.addEventListener('click', async event => {
        event.stopPropagation(); move.disabled = true;
        try { await postJSON('/api/video/characters/trash', {id:character.id}); await loadVideoCharacters(); setVideoFeedback('videoCharacterActionFeedback', `${character.name} moved to the Bin.`, 'success'); }
        catch (error) { setVideoFeedback('videoCharacterActionFeedback', `Character was not moved. ${error.message}`, 'error'); move.disabled = false; }
      }); actions.append(move); menu.append(actions);
      menu.addEventListener('click', event => event.stopPropagation());
      wrapper.append(card, menu); list.append(wrapper);
    }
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
    optionalNode('videoCharacterDetailsTitle').textContent = character.name;
    const details = optionalNode('videoCharacterDetails');
    details.replaceChildren();
    const specs = character.video_specs || {};
    const fields = [
      ['Visual identity', character.description],
      ['Dialogue style', character.dialogue_style],
      ['Character voice', character.voice_name],
      ['Voice direction', character.voice_description],
      ['Image-generation guidance', character.image_guidance],
      ['Aspect ratio', specs.aspect_ratio || '16:9'],
      ['Frame rate', `${specs.frame_rate || '24'} fps`],
      ['Resolution', specs.resolution || '320p'],
      ['Video style', specs.style],
    ];
    for (const [label, value] of fields) {
      if (!value && ['Dialogue style','Character voice','Voice direction','Image-generation guidance','Video style'].includes(label)) continue;
      const term = document.createElement('dt'); term.textContent = label;
      const description = document.createElement('dd'); description.textContent = String(value || '');
      details.append(term, description);
    }
    setCharacterView('details');
  }

  function showCharacterForm(character = null) {
    editingVideoCharacterId = character?.id || '';
    optionalNode('videoCharacterFormTitle').textContent = character ? `Edit ${character.name}` : 'Add Character';
    optionalNode('videoCharacterName').value = character?.name || '';
    optionalNode('videoCharacterDescription').value = character?.description || '';
    optionalNode('videoCharacterDialogue').value = character?.dialogue_style || '';
    optionalNode('videoCharacterVoiceName').value = character?.voice_name || '';
    optionalNode('videoCharacterVoiceDescription').value = character?.voice_description || '';
    optionalNode('videoCharacterImageGuidance').value = character?.image_guidance || '';
    const specs = character?.video_specs || {};
    optionalNode('videoCharacterAspect').value = specs.aspect_ratio || '16:9';
    optionalNode('videoCharacterFps').value = specs.frame_rate || '24';
    optionalNode('videoCharacterResolution').value = specs.resolution || '320p';
    optionalNode('videoCharacterStyle').value = specs.style || '';
    const submit = optionalNode('videoCharacterForm')?.querySelector('button[type="submit"]');
    if (submit) submit.textContent = character ? 'Update character configuration' : 'Save character configuration';
    setCharacterView('form');
    optionalNode('videoCharacterName').focus();
  }

  function cancelCharacterForm() {
    const character = videoCharacters.find(item => item.id === editingVideoCharacterId);
    if (character) showCharacterDetails(character);
    else { editingVideoCharacterId = ''; setCharacterView('gallery'); }
  }

  async function removeSelectedCharacter(button) {
    const character = videoCharacters.find(item => item.id === editingVideoCharacterId);
    if (!character) return;
    button.disabled = true;
    try {
      await postJSON('/api/video/characters/trash', { id: character.id });
      await loadVideoCharacters(); editingVideoCharacterId = ''; setCharacterView('gallery');
      setVideoFeedback('videoCharacterActionFeedback', `${character.name} moved to the Temporary Bin. Existing project snapshots are preserved.`, 'success');
    } catch (error) {
      setVideoFeedback('videoCharacterActionFeedback', `Character was not removed. ${error.message}`, 'error');
    } finally { button.disabled = false; }
  }

  function downloadCharacter(character) {
    const blob = new Blob([JSON.stringify(character, null, 2)], { type: 'application/json' });
    const url = URL.createObjectURL(blob); const link = document.createElement('a');
    link.href = url; link.download = `${String(character.name || 'character').replace(/[^a-z0-9_-]+/gi, '_')}.json`;
    link.click(); globalThis.setTimeout(() => URL.revokeObjectURL(url), 1000);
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
    const response = await fetch('/api/video/projects', { cache: 'no-store' });
    const data = await response.json();
    if (!response.ok) throw new Error(data.error || 'Could not load video projects.');
    const modelList = document.getElementById('videoModels');
    modelList.replaceChildren();
    for (const model of data.models || []) {
      const item = document.createElement('li');
      item.textContent = `${model.name} · ${model.status.replaceAll('_', ' ')}`;
      const detail = document.createElement('small'); detail.textContent = model.message; item.append(detail); modelList.append(item);
    }
    const projects = document.getElementById('videoProjects');
    projects.replaceChildren();
    document.getElementById('videoProjectCount').textContent = String((data.projects || []).length);
    document.getElementById('videoProjectsEmpty').hidden = Boolean((data.projects || []).length);
    const canGenerate = Boolean(data.generation_enabled);
    if (data.projects?.length) for (const project of data.projects) projects.append(videoProjectNode(project, canGenerate));
  }

  async function saveProject(button = document.getElementById('videoCreateButton')) {
    button.disabled = true; button.setAttribute('aria-busy', 'true'); button.textContent = 'Saving…';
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
      button.textContent = button.id === 'videoDraftButton' ? (activeProjectId ? 'Update video draft' : 'Save video draft') : activeProjectId ? 'Update project draft' : videoMode === 'script' ? 'Save video draft' : 'Generate story plan with Tara';
    }
  }

  async function generatePrompt() {
    if (videoMode !== 'prompt') {
      setVideoFeedback('videoSaveFeedback', 'Choose Story plan from a topic or brief to have Tara generate a prompt.', 'error');
      return;
    }
    const button = document.getElementById('videoCreateButton');
    button.disabled = true; button.setAttribute('aria-busy', 'true'); button.textContent = 'Writing story plan…';
    setVideoFeedback('videoSaveFeedback', 'Tara is writing the timed story plan and character bible with the selected local model…', 'saving');
    try {
      if (ensureConversation) await ensureConversation(projectPayload());
      const request = projectPayload();
      sourceBrief = request.prompt;
      const result = await postJSON('/api/video/story-plan', request);
      renderStoryPlan(result.story_plan);
      storyPlanOriginalText = result.prompt;
      document.getElementById('videoPrompt').value = result.prompt;
      document.getElementById('videoPromptPreview').value = result.prompt;
      promptReady = true;
      storyPlanRegenerated = true;
      markProjectDirty();
      document.getElementById('videoDraftButton').textContent = activeProjectId ? 'Update video draft' : 'Save video draft';
      document.getElementById('videoUpdatedPromptTab').disabled = false;
      setPane('prompt');
      setVideoFeedback('videoSaveFeedback', 'Story plan generated. Review it, then save it as a video draft.', 'success');
    } catch (error) {
      setVideoFeedback('videoSaveFeedback', `Prompt was not generated. ${error.message}`, 'error');
    } finally {
      button.disabled = false; button.removeAttribute('aria-busy'); button.textContent = activeProjectId ? 'Update project draft' : 'Generate story plan with Tara';
    }
  }

  function bind() {
    const projectForm = document.getElementById('videoProjectForm');
    projectForm.dataset.dirty = 'false';
    baselinePayload = JSON.stringify(projectPayload());
    projectForm.addEventListener('input', markProjectDirty);
    projectForm.addEventListener('change', markProjectDirty);
    optionalNode('videoCharacterChoices')?.addEventListener('change', () => {
      const selected = selectedCharacterIds();
      if (selected.length === 1) {
        const profile = videoCharacters.find(character => character.id === selected[0]);
        const specs = profile?.video_specs;
        if (specs) {
          document.getElementById('videoAspect').value = specs.aspect_ratio || '16:9';
          document.getElementById('videoFps').value = specs.frame_rate || '24';
          document.getElementById('videoResolution').value = specs.resolution || '320p';
        }
      }
      markProjectDirty();
    });
    document.getElementById('videoScriptMode').addEventListener('click', () => { setVideoMode('script'); markProjectDirty(); });
    document.getElementById('videoPromptMode').addEventListener('click', () => { setVideoMode('prompt'); markProjectDirty(); });
    document.getElementById('videoNarration').addEventListener('change', event => { if (event.currentTarget.checked) document.getElementById('videoLipSynced').checked = false; });
    document.getElementById('videoLipSynced').addEventListener('change', event => { if (event.currentTarget.checked) document.getElementById('videoNarration').checked = false; });
    for (const [name, [tabId]] of Object.entries(panes)) document.getElementById(tabId).addEventListener('click', () => {
      if (name === 'prompt' && !promptReady) return;
      setPane(name);
    });
    document.getElementById('videoDraftButton').addEventListener('click', () => saveProject(document.getElementById('videoDraftButton')));
    const regenerateButton = optionalNode('videoRegenerateButton');
    if (regenerateButton) regenerateButton.addEventListener('click', async () => {
      document.getElementById('videoPrompt').value = sourceBrief || document.getElementById('videoPrompt').value;
      setPane('create');
      await generatePrompt();
    });
    document.getElementById('videoPrompt').addEventListener('input', () => {
      if (promptReady) document.getElementById('videoPromptPreview').value = document.getElementById('videoPrompt').value;
    });
    document.getElementById('videoPromptPreview').addEventListener('input', () => {
      markProjectDirty();
      document.getElementById('videoPrompt').value = document.getElementById('videoPromptPreview').value;
      const note = optionalNode('videoStoryboardEditNote');
      if (note && storyPlan) note.textContent = document.getElementById('videoPromptPreview').value === storyPlanOriginalText
        ? 'Saved separately as scenes, timed shots, character references, and dialogue records.'
        : 'The generation prompt has manual edits; the structured storyboard below remains Tara’s original generated plan.';
    });
    document.getElementById('videoEditTopicButton').addEventListener('click', () => setPane('create'));
    document.addEventListener('tara:open-video-studio', async event => {
      const view = ['settings', 'library'].includes(event.detail?.view) ? event.detail.view : 'project';
      const conversationId = String(event.detail?.conversationId || '');
      const studio = document.getElementById('videoDialog');
      studio.classList.toggle('studio-settings-only', view !== 'project');
      studio.classList.toggle('studio-library-only', view === 'library');
      studio.classList.toggle('new-project-mode', view === 'project');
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
      studio.classList.remove('hidden');
      document.body.classList.add('workspace-open');
      const workspaceTitle = document.getElementById('workspaceTitle');
      if (workspaceTitle) workspaceTitle.textContent = view === 'settings' ? 'Video Studio - Local Setup' : `Video Studio - ${view === 'library' ? ({images:'Images',videos:'Videos',characters:'Characters',bin:'Temporary Bin'}[event.detail?.section] || 'Images') : 'Create'}`;
      const workspaceSubtitle = document.getElementById('workspaceSubtitle');
      if (workspaceSubtitle) workspaceSubtitle.textContent = view === 'settings' ? 'Configure local video generation' : view === 'library' ? 'Manage studio library items' : 'Plan scenes and create a video';
      document.getElementById('videoContent').scrollTop = 0;
      setVideoFeedback('videoSaveFeedback', 'Loading saved projects…', 'saving');
      setVideoFeedback('videoSettingsFeedback', '', '');
      try {
        const response = await fetch('/api/settings', { cache: 'no-store' });
        const settings = await response.json();
        if (!response.ok) throw new Error(settings.error || 'Could not load Tara settings.');
        const output = settings.output_directories?.videos || 'No video export folder is configured in Settings → Save locations.';
        document.getElementById('videoDestination').textContent = `Final exports destination: ${output}`;
        document.getElementById('videoWorkingDirectory').value = settings.video_working_directory || '';
        document.getElementById('ltxModelPath').value = settings.ltx_model_path || '';
        document.getElementById('videoLicenseAcceptance').checked = Boolean(settings.ltx_terms_acknowledged);
        document.getElementById('videoLicenseButton').disabled = Boolean(settings.ltx_terms_acknowledged);
        if (settings.ltx_terms_acknowledged) setVideoFeedback('videoLicenseFeedback', 'Model terms acknowledged on this Mac.', 'success');
        await loadVideoCharacters(); await loadVideoProjects();
        if (view === 'project' && document.getElementById('videoProjectForm').dataset.conversationId === conversationId) {
          const conversationTitle = String(event.detail?.conversationTitle || 'Video Project');
          if (!restoreDraft(conversationId) && !conversationId.startsWith('local-')) document.getElementById('videoTitle').value = conversationTitle;
        }
        setVideoFeedback('videoSaveFeedback', '', '');
      } catch (error) { setVideoFeedback('videoSaveFeedback', `Could not load video projects. ${error.message}`, 'error'); }
    });
    document.getElementById('videoProjectForm').addEventListener('submit', async event => {
      event.preventDefault();
      if (activeProjectId || videoMode === 'script') await saveProject();
      else await generatePrompt();
    });
    document.getElementById('videoSettingsForm').addEventListener('submit', async event => {
      event.preventDefault();
      const button = event.currentTarget.querySelector('button[type="submit"]');
      button.disabled = true; button.setAttribute('aria-busy', 'true'); setVideoFeedback('videoSettingsFeedback', 'Saving local video settings…', 'saving');
      try {
        await postJSON('/api/video/settings', { working_directory: document.getElementById('videoWorkingDirectory').value, ltx_model_path: document.getElementById('ltxModelPath').value });
        await loadVideoProjects(); setVideoFeedback('videoSettingsFeedback', 'Local video settings saved.', 'success');
      } catch (error) { setVideoFeedback('videoSettingsFeedback', `Settings were not saved. ${error.message}`, 'error'); }
      finally { button.disabled = false; button.removeAttribute('aria-busy'); }
    });
    document.getElementById('videoLicenseForm').addEventListener('submit', async event => {
      event.preventDefault();
      if (!document.getElementById('videoLicenseAcceptance').checked) {
        setVideoFeedback('videoLicenseFeedback', 'Review the LTX‑2 and Gemma terms for LTX‑2.3, then check the agreement box to continue.', 'error');
        return;
      }
      const button = document.getElementById('videoLicenseButton');
      button.disabled = true; button.setAttribute('aria-busy', 'true');
      setVideoFeedback('videoLicenseFeedback', 'Saving your model terms acknowledgement…', 'saving');
      try {
        await postJSON('/api/video/license', { ltx: true, gemma: true });
        await loadVideoProjects();
        setVideoFeedback('videoLicenseFeedback', 'Acknowledgement saved. LTX‑2.3 generation is enabled for validation clips up to 30 seconds.', 'success');
      } catch (error) {
        setVideoFeedback('videoLicenseFeedback', `Acknowledgement was not saved. ${error.message}`, 'error');
        button.disabled = false;
      } finally { button.removeAttribute('aria-busy'); }
    });
    const characterForm = optionalNode('videoCharacterForm');
    optionalNode('videoCharacterAdd')?.addEventListener('click', () => showCharacterForm());
    optionalNode('videoCharacterBack')?.addEventListener('click', () => { editingVideoCharacterId = ''; setCharacterView('gallery'); });
    optionalNode('videoCharacterEdit')?.addEventListener('click', () => showCharacterForm(videoCharacters.find(item => item.id === editingVideoCharacterId)));
    optionalNode('videoCharacterRemove')?.addEventListener('click', event => removeSelectedCharacter(event.currentTarget));
    optionalNode('videoCharacterDownload')?.addEventListener('click', () => {
      const character = videoCharacters.find(item => item.id === editingVideoCharacterId);
      if (character) downloadCharacter(character);
    });
    optionalNode('videoCharacterCancel')?.addEventListener('click', cancelCharacterForm);
    if (characterForm) characterForm.addEventListener('submit', async event => {
      event.preventDefault();
      const button = event.currentTarget.querySelector('button[type="submit"]');
      button.disabled = true;
      try {
        const editingId = editingVideoCharacterId;
        const submittedName = optionalNode('videoCharacterName')?.value || '';
        const saved = await postJSON('/api/video/characters', {
          id: editingVideoCharacterId,
          name: optionalNode('videoCharacterName')?.value || '',
          description: optionalNode('videoCharacterDescription')?.value || '',
          dialogue_style: optionalNode('videoCharacterDialogue')?.value || '',
          voice_name: optionalNode('videoCharacterVoiceName')?.value || '',
          voice_description: optionalNode('videoCharacterVoiceDescription')?.value || '',
          image_guidance: optionalNode('videoCharacterImageGuidance')?.value || '',
          video_specs: {
            aspect_ratio: optionalNode('videoCharacterAspect')?.value || '16:9',
            frame_rate: optionalNode('videoCharacterFps')?.value || '24',
            resolution: optionalNode('videoCharacterResolution')?.value || '320p',
            style: optionalNode('videoCharacterStyle')?.value || '',
          },
        });
        optionalNode('videoCharacterName').value = '';
        optionalNode('videoCharacterDescription').value = '';
        optionalNode('videoCharacterDialogue').value = '';
        for (const id of ['videoCharacterVoiceName','videoCharacterVoiceDescription','videoCharacterImageGuidance','videoCharacterStyle']) if (optionalNode(id)) optionalNode(id).value = '';
        if (optionalNode('videoCharacterAspect')) optionalNode('videoCharacterAspect').value = '16:9';
        if (optionalNode('videoCharacterFps')) optionalNode('videoCharacterFps').value = '24';
        if (optionalNode('videoCharacterResolution')) optionalNode('videoCharacterResolution').value = '320p';
        editingVideoCharacterId = '';
        button.textContent = 'Save character configuration';
        await loadVideoCharacters();
        const savedId = editingId || saved?.character?.id || '';
        const updated = videoCharacters.find(character => character.id === savedId)
          || videoCharacters.find(character => character.name === submittedName);
        if (updated) showCharacterDetails(updated);
        else setCharacterView('gallery');
        setVideoFeedback('videoCharacterActionFeedback', editingId ? 'Character configuration updated.' : 'Character configuration saved.', 'success');
      } catch (error) {
        setVideoFeedback('videoCharacterFeedback', `Character was not saved. ${error.message}`, 'error');
      } finally { button.disabled = false; }
    });
  }

  return { bind, loadVideoProjects, loadVideoCharacters, showCharacterGallery, showCharacterForm, cancelCharacterForm, setVideoMode, setVideoFeedback, videoProjectNode, resetProjectForm, restoreDraft, setPane, hasUnsavedDraft, hasSavedProject, hasUnsavedChanges, stashDraft, unsavedDraftTitles, listUnsavedDrafts, discardDraft, forgetConversation };
});
