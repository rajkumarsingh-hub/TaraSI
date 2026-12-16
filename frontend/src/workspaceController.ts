// @ts-nocheck
import createVideoProjects from './videoProjectController'

// The controller owns asynchronous work and communicates with React views by
// workspace events. Its document listeners are scoped to the workspace mount.
export function startWorkspaceController() {
  const disposers = []
  function listen(target, type, callback, options) {
    target.addEventListener(type, callback, options)
    disposers.push(() => target.removeEventListener(type, callback, options))
  }

    const messagesEl = document.getElementById('messages');
    const welcomeEl = document.getElementById('welcome');
    function setWelcomeVisible(visible){welcomeEl.dispatchEvent(new CustomEvent('tara:welcome-visibility',{detail:{visible}}));}
    const conversationNavigator = document.getElementById('conversationNavigator');
    const conversationBookmarkList = document.getElementById('conversationBookmarkList');
    let inputEl = null;
    document.getElementById('composerInputMount').addEventListener('tara:composer-input-ready',event=>{inputEl=event.detail.input;});
    const sendButton = document.getElementById('sendButton');
    const micButton = document.getElementById('micButton');
    const chatModelSelect = document.getElementById('chatModelSelect');
    const attachmentInput = document.getElementById('attachmentInput');
    const attachmentTray = document.getElementById('attachmentTray');
    const selectedAttachments = [];
    const handsFreeButton = document.getElementById('handsFreeButton');
    const chatScroll = document.getElementById('chatScroll');
    const responseMode = document.getElementById('responseMode');
    let busy = false;
    let cancelRequested = false;
    let recorder = null;
    let mediaStream = null;
    let audioContext = null;
    let analyser = null;
    let vadTimer = null;
    let handsFreeEnabled = false;
    let voiceStartedAt = 0;
    let lastVoiceAt = 0;
    let pollGeneration = 0;
    let discardRecording = false;
    let activeJobId = null;
    let turnStarting = false;
    let activeAssistant = null;
    let pendingDirections = [];
    let transcribingAudio = false;
    let voiceEnrollmentActive = false;
    let activeSpeakerEnrollment = null;
    let enrollmentFlowOpen = false;
    let loadedSettings = null;
    let activeConversationId = crypto.randomUUID().replaceAll('-','');
    let activeUserId = null;
    let voiceDraftPending = false;
    let conversationMergedDuringTurn = false;
    let conversationItems = [];
    const workingConversationIds = new Set();
    let activeTurnPair = null;
    let modelDiscoveryPoll = null;
    let modelDiscoverySnapshot = null;
    let modelSetupPoll = null;
    let modelUsagePoll = null;
    let modelUsageCheckGeneration = 0;
    let modelUsageRequestAbort = null;
    let verifiedModelUsage = null;
    let modelUsageTabSelected = false;

    function updateVoiceHint(text) {
      syncSendButton();
      const hint = document.getElementById('composerHint');
      const message = text || (handsFreeEnabled
        ? 'Hands-free is on · pause when you finish speaking · click Hands-free to turn it off'
        : 'Mic: click to start/finish voice typing · Use Hands-free for continuous conversation');
      if (hint.dataset.reactVoiceHint === 'true') {
        hint.dispatchEvent(new CustomEvent('tara:voice-hint', {detail:{text:message}}));
      } else {
        hint.textContent = message;
      }
    }

    function setWorkspaceTitle(text) {
      const element = document.getElementById('workspaceTitle');
      if (!element) return;
      if (element.dataset.reactWorkspaceTitle === 'true') {
        element.dispatchEvent(new CustomEvent('tara:workspace-title', {detail:{text}}));
      } else {
        element.textContent = text;
      }
    }

    function setWorkspaceSubtitle(text) {
      const element = document.getElementById('workspaceSubtitle');
      if (!element) return;
      if (element.dataset.reactWorkspaceSubtitle === 'true') {
        element.dispatchEvent(new CustomEvent('tara:workspace-subtitle', {detail:{text}}));
      } else {
        element.textContent = text;
      }
    }

    function syncSendButton() {
      const working = busy || turnStarting || Boolean(activeJobId) || transcribingAudio;
      const composer=document.getElementById('composer');
      composer.dataset.busy=String(busy);
      composer.dataset.turnStarting=String(turnStarting);
      if (sendButton.dataset.reactSendIcon === 'true') {
        sendButton.dispatchEvent(new CustomEvent('tara:send-icon', {detail:{working}}));
      } else {
        sendButton.classList.toggle('is-stop', working);
        sendButton.innerHTML = working
          ? '<svg viewBox="0 0 24 24" fill="currentColor" aria-hidden="true"><rect x="6" y="6" width="12" height="12" rx="2"/></svg>'
          : '<svg viewBox="0 0 24 24" fill="currentColor" aria-hidden="true"><path d="M2.01 21 23 12 2.01 3 2 10l15 2-15 2z"></path></svg>';
      }
    }
    function setSendButtonDisabled(disabled,title='') {
      if(sendButton.dataset.reactSendIcon==='true')sendButton.dispatchEvent(new CustomEvent('tara:send-disabled',{detail:{disabled,title}}));
      else {sendButton.disabled=disabled;if(title)sendButton.title=title;}
    }

    async function cancelCurrentWork() {
      if (!(busy || turnStarting || activeJobId || transcribingAudio || recorder || handsFreeEnabled)) return;
      cancelRequested = true;
      if (handsFreeEnabled) stopHandsFree();
      document.dispatchEvent(new CustomEvent('tara:voice-recording-stop-all'));
      if (recorder && recorder.state === 'recording') {
        discardRecording = true;
        recorder.stop();
      }
      if (activeJobId) {
        setSendButtonDisabled(true,'Stopping current work…');
        try { await postJSON('/api/turn/cancel', {job_id:activeJobId}); }
        catch (error) { toast(error.message); setSendButtonDisabled(false); }
      } else if (!turnStarting) {
        busy = false; transcribingAudio = false; setSendButtonDisabled(false);
        updateVoiceHint('Stopped.');
      }
      updateVoiceHint('Stopping current work…');
    }

    function toast(text) {
      const el = document.getElementById('toast');
      if (!el) return;
      el.dataset.message=text;
      el.dispatchEvent(new CustomEvent('tara:toast-show',{detail:{message:text}}));
    }
    function setModelStatusText(id,text){
      const mount=document.getElementById(id);
      if(!mount)return;
      mount.dataset.statusText=text;
      mount.dispatchEvent(new CustomEvent('tara:model-status-text',{detail:{text}}));
    }
    function setModelCapabilityFeedback(text){setModelStatusText('modelCapabilityFeedback',text);}
    function setModelSetupMachineStatus(text){setModelStatusText('modelSetupMachine',text);}
    let confirmDialogSequence=0;
    const confirmDialogResolvers=new Map();
    const confirmDialogMount=document.getElementById('confirmDialogMount');
    confirmDialogMount.addEventListener('tara:confirm-dialog-result',event=>{
      const {id,value}=event.detail||{};
      const resolve=confirmDialogResolvers.get(id);
      if(!resolve)return;
      confirmDialogResolvers.delete(id);resolve(value);
    });
    let adminPasswordDialogSequence=0;
    const adminPasswordDialogResolvers=new Map();
    const adminPasswordDialogMount=document.getElementById('adminPasswordDialogMount');
    adminPasswordDialogMount.addEventListener('tara:admin-password-result',event=>{
      const {id,value}=event.detail||{};
      const resolve=adminPasswordDialogResolvers.get(id);
      if(!resolve)return;
      adminPasswordDialogResolvers.delete(id);resolve(value);
    });
    let textPromptSequence=0;
    const textPromptResolvers=new Map();
    const textPromptDialogMount=document.getElementById('textPromptDialogMount');
    textPromptDialogMount.addEventListener('tara:text-prompt-result',event=>{
      const {id,value}=event.detail||{};
      const resolve=textPromptResolvers.get(id);
      if(!resolve)return;
      textPromptResolvers.delete(id);resolve(value);
    });
    function requestConfirmDialog(kind,options={}){
      return new Promise(resolve=>{
        const id=++confirmDialogSequence;confirmDialogResolvers.set(id,resolve);
        confirmDialogMount.dispatchEvent(new CustomEvent('tara:confirm-dialog-open',{detail:{id,kind,...options}}));
      });
    }
    function confirmAction(message, detail = '') { return requestConfirmDialog('confirm',{message,detail}); }
    function chooseConversationConflict(existingTitle) { return requestConfirmDialog('conversation-conflict',{existingTitle}); }
    function requestAdminPassword(action){
      return new Promise(resolve=>{
        const id=++adminPasswordDialogSequence;adminPasswordDialogResolvers.set(id,resolve);
        adminPasswordDialogMount.dispatchEvent(new CustomEvent('tara:admin-password-open',{detail:{id,action}}));
      });
    }
    function requestTextInput(message,initialValue=''){
      return new Promise(resolve=>{
        const id=++textPromptSequence;textPromptResolvers.set(id,resolve);
        textPromptDialogMount.dispatchEvent(new CustomEvent('tara:text-prompt-open',{detail:{id,message,initialValue}}));
      });
    }
    async function requestMicrophoneStream(constraints) {
      if(document.getElementById('voiceTranscriptionMount')?.dataset.reactVoiceTranscription==='true'){
        return await new Promise((resolve,reject)=>document.dispatchEvent(new CustomEvent('tara:microphone-request',{detail:{constraints,resolve,reject}})));
      }
      let timedOut = false;
      let timer;
      const request = navigator.mediaDevices.getUserMedia(constraints);
      request.then(stream => {
        if (timedOut) stream.getTracks().forEach(track => track.stop());
      }).catch(() => {});
      try {
        return await Promise.race([request, new Promise((_, reject) => {
          timer = setTimeout(() => {
            timedOut = true;
            reject(new Error('Microphone access did not finish within 30 seconds. Check System Settings → Privacy & Security → Microphone, make sure Tara is allowed, then try again.'));
          }, 30000);
        })]);
      } finally { clearTimeout(timer); }
    }
    function scrollToBottom() { chatScroll.scrollTop = chatScroll.scrollHeight; }
    function layoutConversationNavigator() {
      const main=document.querySelector('.main');
      const topbar=document.querySelector('.topbar');
      const composerWrap=document.querySelector('.composer-wrap');
      if(!main||!topbar||!composerWrap)return;
      conversationNavigator.style.top=`${topbar.offsetHeight+8}px`;
      conversationNavigator.style.bottom=`${Math.max(0,main.clientHeight-composerWrap.offsetTop+5)}px`;
    }
    function syncConversationNavigator() {
      const pairs=[...messagesEl.querySelectorAll('.turn-pair')];
      if(conversationBookmarkList.dataset.reactConversationBookmarks!=='true')conversationNavigator.classList.toggle('hidden',pairs.length===0);
      const savedBookmarks=readConversationBookmarks();
      const items=[];
      for(const pair of pairs){
        if(!pair.dataset.navigatorId)pair.dataset.navigatorId=crypto.randomUUID();
        const message=getUserMessageText(pair.querySelector('.message.user .bubble'))||'Message pair';
        const snippet=message.replace(/\s+/g,' ').trim();
        const bookmarkId=pair.dataset.episodeId||pair.dataset.navigatorId;
        items.push({target:pair.dataset.navigatorId,bookmarkId,createdAt:Number(pair.dataset.createdAt||0),snippet:snippet.slice(0,100),current:false,saved:savedBookmarks.has(bookmarkId),visible:false});
      }
      conversationBookmarkList.dataset.bookmarkState=JSON.stringify({items});
      conversationBookmarkList.dispatchEvent(new CustomEvent('tara:conversation-bookmarks-state',{detail:items}));
      updateCurrentConversationBookmark();
      layoutConversationNavigator();
    }
    conversationBookmarkList.addEventListener('tara:conversation-bookmark-activate',event=>{
      const {target:navigatorId,bookmarkId}=event.detail||{};
      const target=messagesEl.querySelector(`.turn-pair[data-navigator-id="${navigatorId}"]`);if(!target)return;
      const bookmarks=readConversationBookmarks();
      if(bookmarks.has(bookmarkId))bookmarks.delete(bookmarkId);else bookmarks.add(bookmarkId);
      writeConversationBookmarks(bookmarks);
      const top=target.getBoundingClientRect().top-chatScroll.getBoundingClientRect().top+chatScroll.scrollTop-18;
      chatScroll.scrollTo({top,behavior:'smooth'});
      syncConversationNavigator();
    });
    function conversationBookmarkStorageKey(){return `tara:conversation-bookmarks:${activeUserId||'default'}:${activeConversationId}`;}
    function readConversationBookmarks(){
      try{return new Set(JSON.parse(localStorage.getItem(conversationBookmarkStorageKey())||'[]'));}catch{return new Set();}
    }
    function writeConversationBookmarks(bookmarks){
      try{localStorage.setItem(conversationBookmarkStorageKey(),JSON.stringify([...bookmarks]));}catch{}
    }
    let bookmarkUpdateScheduled=false;
    function updateCurrentConversationBookmark() {
      if(bookmarkUpdateScheduled)return;
      bookmarkUpdateScheduled=true;
      requestAnimationFrame(()=>{
        bookmarkUpdateScheduled=false;
        const pairs=[...messagesEl.querySelectorAll('.turn-pair')];
        if(!pairs.length)return;
        const root=chatScroll.getBoundingClientRect();
        const viewportTop=root.top,viewportBottom=root.bottom;
        const anchor=root.top+Math.min(110,chatScroll.clientHeight*.24);
        let selected=pairs[0],distance=Infinity;
        for(const pair of pairs){
          const rect=pair.getBoundingClientRect();
          if(rect.top<=anchor&&rect.bottom>=anchor){selected=pair;distance=-1;break;}
          const candidate=Math.abs(rect.top-anchor);
          if(candidate<distance){selected=pair;distance=candidate;}
        }
        let previousItems=[];try{previousItems=JSON.parse(conversationBookmarkList.dataset.bookmarkState||'{"items":[]}').items||[];}catch{}
        const items=pairs.map(pair=>{
          const rect=pair.getBoundingClientRect();
          const previous=previousItems.find(item=>item.target===pair.dataset.navigatorId)||{};
          return {...previous,target:pair.dataset.navigatorId,bookmarkId:pair.dataset.episodeId||pair.dataset.navigatorId,current:pair===selected,visible:Boolean(rect&&rect.bottom>viewportTop&&rect.top<viewportBottom)};
        });
        conversationBookmarkList.dataset.bookmarkState=JSON.stringify({items});
        conversationBookmarkList.dispatchEvent(new CustomEvent('tara:conversation-bookmarks-state',{detail:items}));
      });
    }
    async function copyText(text, description) {
      try {
        if(navigator.clipboard?.writeText) await navigator.clipboard.writeText(text);
        else await postJSON('/api/clipboard',{text});
        toast(`${description} copied.`);
      } catch(error) {
        try { await postJSON('/api/clipboard',{text});toast(`${description} copied.`); }
        catch(fallbackError) { toast(`Could not copy ${description.toLowerCase()}. ${fallbackError.message}`); }
      }
    }
    function makeTurnPair({id=null, createdAt=Date.now()/1000, conversationId=activeConversationId}={}) {
      setWelcomeVisible(false);
      const historyMount=document.getElementById('conversationHistoryMount');
      if(historyMount?.dataset.reactConversationHistory==='true'){
        const turnId=String(id??crypto.randomUUID());
        return new Promise(resolve=>historyMount.dispatchEvent(new CustomEvent('tara:live-turn-create-request',{detail:{id:turnId,createdAt,conversationId,resolve}}))).then(pair=>{scrollToBottom();return pair;});
      }
      const pair=document.createElement('section');pair.className='turn-pair';
      pair.dataset.navigatorId=crypto.randomUUID();
      if(id!==null&&id!==undefined)pair.dataset.episodeId=String(id);
      pair.dataset.createdAt=String(createdAt);pair.dataset.conversationId=conversationId;
      messagesEl.append(pair);scrollToBottom();return pair;
    }
    function addMessageMeta(row, role, getText) {
      const meta=document.createElement('div');meta.className='message-meta';
      const time=document.createElement('time');
      const timestamp=Number(activeTurnPair?.dataset.createdAt||Date.now()/1000);
      time.dateTime=new Date(timestamp*1000).toISOString();time.dataset.reactMessageTime='true';time.dataset.timestamp=String(timestamp);meta.append(time);
      const tools=document.createElement('div');tools.className='message-tools';
      tools.dataset.reactMessageToolbar='true';tools.dataset.messageRole=role;
      tools.dataset.versionState=JSON.stringify({count:0,index:0});
      const attachedFiles=role==='user'&&getText().includes('[Attached files:');
      tools.dataset.editDisabled=String(busy||!activeTurnPair?.dataset.episodeId||attachedFiles);
      tools.dataset.deleteDisabled=String(busy||!activeTurnPair?.dataset.episodeId);
      meta.append(tools);row.querySelector('.message-content').append(meta);
    }
    listen(document, 'tara:message-pair-delete-complete',async event=>{
      const {pair,episodeId,result={}}=event.detail||{};
      if(!pair)return;
      if(episodeId){const bookmarks=readConversationBookmarks();bookmarks.delete(String(episodeId));writeConversationBookmarks(bookmarks);}
      if(!pair.closest('#conversationHistoryMount')?.dataset.reactConversationHistory)pair.remove();syncConversationNavigator();
      if(result.conversation_deleted){activeConversationId=crypto.randomUUID().replaceAll('-','');setWorkspaceTitle('Chat with Tara');clearChatMessages();}
      try{
        await refreshConversations();
        toast(result.temporary_artifacts_removed?`Message pair deleted. Removed ${result.temporary_artifacts_removed} temporary file${result.temporary_artifacts_removed===1?'':'s'}.`:'Message pair deleted.');
      }catch(error){toast(`Message pair deleted, but the conversation list could not refresh. ${error.message}`);}
    });
    function getUserMessageText(bubble){return bubble?.dataset.messageText??bubble?.textContent??'';}
    function setUserMessageText(bubble,text){
      if(!bubble)return;
      const value=String(text||'');bubble.dataset.messageText=value;
      bubble.dispatchEvent(new CustomEvent('tara:user-message-text',{detail:{text:value}}));
    }
    function handleUserMessageEditSubmit(pair,bubble,text){
      if(busy){const message='Wait for Tara to finish before editing a request.';toast(message);bubble.dispatchEvent(new CustomEvent('tara:user-message-edit-rejected',{detail:{message}}));return;}
      const episodeId=Number(pair?.dataset.episodeId||0);if(!episodeId){const message='This request is not saved yet.';toast(message);bubble.dispatchEvent(new CustomEvent('tara:user-message-edit-rejected',{detail:{message}}));return;}
      setUserMessageText(bubble,text);
      bubble.dispatchEvent(new CustomEvent('tara:user-message-edit-accepted',{detail:{text}}));
      submitEditedMessage(pair,bubble,text,episodeId);
    }
    listen(document, 'tara:history-user-message-edit-request',event=>{
      const {pair,bubble,text}=event.detail||{};
      if(pair&&bubble&&typeof text==='string')handleUserMessageEditSubmit(pair,bubble,text);
    });
    async function submitEditedMessage(pair,bubble,text,episodeId){
      if(pair.dataset.reactHistoryTurn==='true')await new Promise(resolve=>pair.dispatchEvent(new CustomEvent('tara:live-turn-message-remove-request',{detail:{role:'assistant',resolve}})));
      else {const oldAssistant=pair.querySelector('.message.assistant');if(oldAssistant)oldAssistant.remove();}
      activeTurnPair=pair;conversationMergedDuringTurn=false;cancelRequested=false;busy=true;turnStarting=true;setSendButtonDisabled(false);updateVoiceHint();
      const assistant=await makeMessage('assistant');activeAssistant=assistant;setWorkStatus(assistant,'Tara is thinking…');setWorkOpen(assistant,true);setWorkRun(assistant,true,'Tara is thinking');let workingConversationId=activeConversationId;
      try{
        await loadPreferences().catch(()=>{});
        const started=await startChatTurn({text,conversation_id:activeConversationId,speak_reply:false,attachments:[],edit_episode_id:episodeId});
        turnStarting=false;activeJobId=started.job_id;activeConversationId=started.conversation_id||activeConversationId;workingConversationId=activeConversationId;setConversationWorking(workingConversationId,true);syncSendButton();
        if(cancelRequested)await postJSON('/api/turn/cancel',{job_id:started.job_id}).catch(error=>toast(error.message));
        await followJob(started.job_id,assistant);
      }catch(error){assistant._turnFailed=true;setAssistantReplyText(assistant._reply,error.message);setWorkStatus(assistant,'Tara could not finish this edited request.');revealAssistantMessageControls(assistant);}
      finally{
        setWorkRun(assistant,false,'Tara finished replying');setConversationWorking(workingConversationId,false);revealAssistantMessageControls(assistant);busy=false;turnStarting=false;activeJobId=null;activeAssistant=null;cancelRequested=false;setSendButtonDisabled(false);activeTurnPair=null;updateVoiceHint();
        try{await loadHistory(activeConversationId);await refreshActiveConversationHistory();}catch(error){toast(error.message);}
      }
    }
    function setReplyVersions(pair,entry){
      const tools=pair.querySelector('.message.user .message-tools');if(!tools)return;
      const versions=[...(entry.versions||[]),{user:entry.user,assistant:entry.assistant,created_at:entry.created_at,duration_seconds:entry.duration_seconds}];
      tools.dataset.versions=JSON.stringify(versions);const index=versions.length-1;
      tools.dataset.versionState=JSON.stringify({count:versions.length,index});
      tools.dispatchEvent(new CustomEvent('tara:message-version-state',{detail:{count:versions.length,index}}));
      if(versions.length){const selected=versions[index];const userBubble=pair.querySelector('.message.user .bubble');if(userBubble)setUserMessageText(userBubble,selected.user);const reply=pair.querySelector('.message.assistant .assistant-reply');if(reply)renderRichReply(reply,selected.assistant);}
    }
    function makeMessage(role, text = '', attachments = []) {
      setWelcomeVisible(false);
      const historyMount=document.getElementById('conversationHistoryMount');
      if(historyMount?.dataset.reactConversationHistory==='true'){
        if(!activeTurnPair)throw new Error('A conversation turn is required before adding a message.');
        return new Promise(resolve=>activeTurnPair.dispatchEvent(new CustomEvent('tara:live-turn-message-add-request',{detail:{role,text,attachments,resolve}}))).then(row=>{scrollToBottom();return row;});
      }
      const row = document.createElement('article');
      row.className = `message ${role}`;
      if(role==='assistant')row.dataset.replyInProgress='true';
      if(activeTurnPair?.dataset.reactHistoryTurn==='true')row.dataset.legacyLiveMessage='true';
      if (role === 'assistant') {
        const avatar = document.createElement('div');
        avatar.className = 'avatar'; avatar.dataset.reactAssistantAvatar='true';
        row.append(avatar);
      }
      const content = document.createElement('div'); content.className = 'message-content';
      const speaker = document.createElement('div'); speaker.className = 'speaker'; speaker.dataset.reactMessageSpeaker='true';speaker.dataset.messageLabel=role === 'assistant' ? 'Tara' : 'You';
      content.append(speaker);
      row.append(content);
      if (role === 'user') {
        const bubble = document.createElement('div'); bubble.className = 'bubble'; bubble.textContent = text;
        bubble.dataset.reactUserMessage='true';bubble.dataset.messageText=String(text||'');
        bubble.addEventListener('tara:user-message-edit-submit',event=>handleUserMessageEditSubmit(row.closest('.turn-pair'),bubble,String(event.detail?.text||'')));
        content.append(bubble);
        if(attachments.length){const tray=document.createElement('div');tray.className='message-attachments';tray.dataset.reactMessageAttachments='true';tray._attachmentFiles=attachments;content.append(tray);}
        addMessageMeta(row,role,()=>getUserMessageText(bubble));
      } else {
        const workMount=document.createElement('div');workMount.className='message-work-react';workMount.dataset.reactMessageWork='true';workMount.dataset.workOpen='true';
        workMount.dataset.workState=JSON.stringify({items:[],status:'Tara is getting started…'});
        const reply = document.createElement('div'); reply.className = 'assistant-reply'; reply.dataset.reactAssistantReply='true';
        content.append(workMount, reply);
        row._workMount=workMount; row._reply = reply;
        addMessageMeta(row,role,()=>reply.textContent);
      }
      (activeTurnPair||messagesEl).append(row); scrollToBottom(); return row;
    }
    function revealAssistantMessageControls(row) {
      if(row?.dataset)row.dataset.replyInProgress='false';
    }
    function readMessageWorkState(mount){try{return JSON.parse(mount.dataset.workState||'{"items":[],"status":""}');}catch{return {items:[],status:''};}}
    function updateMessageWork(row,update){
      const mount=row._workMount;if(!mount)return;
      const next=update(readMessageWorkState(mount));
      mount.dataset.workState=JSON.stringify(next);
      mount.dispatchEvent(new CustomEvent('tara:message-work-state',{detail:next}));
    }
    function addWork(row, text) {
      if (!text) return;
      updateMessageWork(row,state=>({...state,items:[...state.items,text]}));
      scrollToBottom();
    }
    function addToolProgress(row,event){
      const mount=row?._workMount;const detail=event||{};
      if(mount?.dataset.reactMessageWork==='true'){mount.dispatchEvent(new CustomEvent('tara:message-work-tool-event',{detail}));scrollToBottom();return;}
      if(detail.type==='tool_start'&&detail.tool==='web_search')addWork(row,`Search: ${detail.provider||'web search'} · Query: ${detail.query||'[sensitive value hidden]'} · URL: ${detail.url||'hidden'}`);
      else if(detail.type==='tool_start'&&detail.tool==='web_fetch')addWork(row,`Read page: ${detail.provider||'public website'} · URL: ${detail.url||'hidden'}`);
      else if(detail.type==='tool_skipped')addWork(row,detail.reason||'Search skipped; no request was sent.');
      else if(detail.type==='tool_result'&&detail.result&&(detail.tool==='web_search'||detail.tool==='web_fetch'))addWork(row,`Result summary: ${detail.result}`);
    }
    function renderAttachmentTray() {
      const files=selectedAttachments.map(file=>({name:file.name,size:file.size}));
      attachmentInput.dataset.attachmentCount=String(selectedAttachments.length);
      attachmentInput.dataset.attachmentBytes=String(selectedAttachments.reduce((sum,file)=>sum+file.size,0));
      attachmentTray.dataset.attachmentState=JSON.stringify({files});
      attachmentTray.hidden=!files.length;
      attachmentTray.dispatchEvent(new CustomEvent('tara:attachment-tray-state',{detail:files}));
    }
    attachmentTray.addEventListener('tara:attachment-remove',event=>{
      const index=Number(event.detail?.index);
      if(!Number.isInteger(index)||index<0||index>=selectedAttachments.length)return;
      selectedAttachments.splice(index,1);renderAttachmentTray();
    });
    function fileToBase64(file) { return file.arrayBuffer().then(buffer=>{const bytes=new Uint8Array(buffer);let binary='';const chunkSize=0x8000;for(let i=0;i<bytes.length;i+=chunkSize)binary+=String.fromCharCode(...bytes.subarray(i,i+chunkSize));return btoa(binary);}); }
    function renderChatModelPicker(catalog, activeModel) {
      if (true) {
        chatModelSelect.dispatchEvent(new CustomEvent('tara:model-picker-updated', {detail:{catalog,activeModel}}));
        return;
      }
      const capability=(catalog?.capabilities||[]).find(item=>item.id==='text_generation');
      const models=capability?.compatible_models||[];chatModelSelect.replaceChildren();
      if(!models.length){const option=new Option(activeModel||'No chat model','');chatModelSelect.append(option);chatModelSelect.disabled=true;return;}
      for(const model of models){const vision=(model.capabilities||[]).includes('video_quality_review');chatModelSelect.append(new Option(`${model.name}${vision?' · Vision':''}`,model.id));}
      const current=models.find(item=>item.name===activeModel)?.id||capability?.selected||models[0].id;
      chatModelSelect.value=current;chatModelSelect.disabled=models.length<2;
    }
    function setWorkStatus(row, text) { updateMessageWork(row,state=>({...state,status:text||''})); }
    function setWorkOpen(row, open) {
      const mount=row._workMount;if(!mount)return;
      mount.dataset.workOpen=String(open);
      mount.dispatchEvent(new CustomEvent('tara:message-work-open',{detail:{open}}));
    }
    function setWorkDuration(row,seconds) {
      if(seconds>0){const mount=row._workMount;if(!mount)return;mount.dataset.workDurationSeconds=String(seconds);mount.dispatchEvent(new CustomEvent('tara:message-work-duration',{detail:{seconds}}));}
    }
    function setWorkRun(row,active,activity='',startedAt=Date.now()) {
      const mount=row?._workMount;if(!mount)return;
      const state={active,activity,startedAt};mount.dataset.workRun=JSON.stringify(state);
      mount.dispatchEvent(new CustomEvent('tara:message-work-run',{detail:state}));
    }
    function revealReply(row, text) {
      renderRichReply(row._reply,text);
      setWorkOpen(row,false);
      scrollToBottom();
    }
    function safeMediaUrl(value){try{const url=new URL(value,location.href);return ['http:','https:','blob:'].includes(url.protocol)||url.protocol==='data:'&&/^data:image\/(png|jpeg|gif|webp|svg\+xml);/i.test(value)?url.href:'';}catch{return '';}}
    function setAssistantReplyText(target,text){if(target?.dataset?.reactAssistantReply==='true')target.dispatchEvent(new CustomEvent('tara:assistant-reply-stream',{detail:{text:String(text||'')}}));else if(target)target.textContent=String(text||'');}
    function renderRichReply(target,text){
      const mount=target;const reactOwned=mount?.dataset?.reactAssistantReply==='true';const source=String(text||'');
      if(reactOwned){mount.dispatchEvent(new CustomEvent('tara:assistant-reply-final',{detail:{text:source}}));return;}
      target.replaceChildren();const parts=[];const appendNode=node=>target.append(node);
      const pieces=source.split(/(```(?:chart|graph)\s*[\s\S]*?```|TARA_DOWNLOADED:(?:image|audio|video|file):[^\s]+|!\[[^\]]*\]\([^\s)]+(?:\s+"[^"]*")?\))/gi);
      for(const piece of pieces){if(!piece)continue;
        const downloaded=piece.match(/^TARA_DOWNLOADED:(image|audio|video|file):([^\s]+)$/i);if(downloaded){const kind=downloaded[1],path=decodeURIComponent(downloaded[2]);if(reactOwned)parts.push({type:'downloaded',kind,path});else appendNode(downloadedArtifact(kind,path));continue;}
        const chart=piece.match(/^```(?:chart|graph)\s*([\s\S]*?)```$/i);
        if(chart){try{const spec=JSON.parse(chart[1]);const values=(spec.values||[]).map(Number).filter(Number.isFinite).slice(0,20);if(values.length){if(reactOwned)parts.push({type:'chart',spec});else{const {holder,caption}=createChartNodes(spec);appendNode(holder);if(caption)appendNode(caption);}continue;}}catch{}}
        const image=piece.match(/^!\[([^\]]*)\]\(([^\s)]+)(?:\s+"([^"]*)")?\)$/);
        if(image){const artifact=image[2].match(/^tara-artifact:([a-f0-9]{32})$/i);if(artifact){const token=artifact[1];const [kind,...nameParts]=String(image[1]||'file:Generated file').split(':');const name=nameParts.join(':')||'Generated file';if(reactOwned)parts.push({type:'artifact',token,kind,name});else if(kind==='image'){const img=document.createElement('img');img.src=`/api/artifacts/${token}`;img.alt=name;img.loading='lazy';img.className='rich-media';img.dataset.artifactToken=token;img.addEventListener('click',()=>openArtifact(token,kind,name));appendNode(img);}else{const tile=document.createElement('button');tile.type='button';tile.className='rich-media artifact-thumb';tile.dataset.artifactToken=token;tile.title=`Open ${name}`;tile.setAttribute('aria-label',`Open ${kind}: ${name}`);const icon=document.createElement('span');icon.className='artifact-icon';icon.textContent=kind==='audio'?'♫':kind==='video'?'▶':'▤';const label=document.createElement('span');label.className='artifact-name';label.textContent=name;tile.append(icon,label);tile.addEventListener('click',()=>openArtifact(token,kind,name));appendNode(tile);}continue;}const url=safeMediaUrl(image[2]);if(url){const name=image[1]||image[3]||'Image';if(reactOwned)parts.push({type:'image',url,name});else{const img=document.createElement('img');img.src=url;img.alt=name;img.loading='lazy';img.className='rich-media';img.addEventListener('click',()=>openMedia(img));appendNode(img);}}continue;}
        const link=piece.match(/^\[([^\]]+)\]\((https?:\/\/[^\s)]+)\)$/)||piece.match(/^(https?:\/\/[^\s<]+)$/);
        if(link){if(reactOwned)parts.push({type:'text',text:piece});else{const a=document.createElement('a');a.href=link[2]||link[1];a.textContent=link[1];a.target='_blank';a.rel='noopener noreferrer';a.className='rich-media-link';target.append(a);}continue;}
        if(reactOwned)parts.push({type:'text',text:piece});else appendFormattedText(target,piece);
      }
      if(reactOwned)mount.dispatchEvent(new CustomEvent('tara:assistant-reply-final',{detail:{parts}}));
    }
    function appendFormattedText(parent,value,depth=0){
      let text=String(value||'');
      if(depth>12){parent.append(document.createTextNode(text));return;}
      const safeTags={b:'strong',strong:'strong',i:'em',em:'em',u:'u',s:'s',del:'s',sub:'sub',sup:'sup',mark:'mark',span:'span'};
      const appendPlain=(end)=>{if(end>0){const plain=text.slice(0,end).replace(/\\([\\`*_{}\[\]()#+.!<>~-])/g,'$1');parent.append(document.createTextNode(plain));text=text.slice(end);}};
      while(text){
        const escaped=text.match(/^\\([\\`*_{}\[\]()#+.!<>~-])/);
        if(escaped){parent.append(document.createTextNode(escaped[1]));text=text.slice(escaped[0].length);continue;}
        const htmlOpen=text.match(/^<(b|strong|i|em|u|s|del|sub|sup|mark|span)(?:\s+style\s*=\s*["']color\s*:\s*(#[0-9a-fA-F]{3,8})["'])?\s*>/i);
        if(htmlOpen){
          const tag=htmlOpen[1].toLowerCase(),closeTag=new RegExp(`<\\/?${tag}\\b[^>]*>`,'ig');closeTag.lastIndex=htmlOpen[0].length;
          let match,nesting=1,closeStart=-1,closeEnd=-1;
          while((match=closeTag.exec(text))){if(match[0].startsWith('</'))nesting--;else nesting++;if(nesting===0){closeStart=match.index;closeEnd=closeTag.lastIndex;break;}}
          if(closeStart>=0){const element=document.createElement(safeTags[tag]);if(tag==='span'&&htmlOpen[2])element.style.color=htmlOpen[2];parent.append(element);appendFormattedText(element,text.slice(htmlOpen[0].length,closeStart),depth+1);text=text.slice(closeEnd);continue;}
        }
        const colorOpen=text.match(/^\{color\s*:\s*(#[0-9a-fA-F]{3,8})\}/i);
        if(colorOpen){const close=text.indexOf('{/color}',colorOpen[0].length);if(close>=0){const element=document.createElement('span');element.style.color=colorOpen[1];parent.append(element);appendFormattedText(element,text.slice(colorOpen[0].length,close),depth+1);text=text.slice(close+8);continue;}}
        const link=text.match(/^\[([^\]]+)\]\((https?:\/\/[^\s)]+)(?:\s+"[^"]*")?\)/i);
        if(link){const anchor=document.createElement('a');anchor.href=link[2];anchor.textContent=link[1];anchor.target='_blank';anchor.rel='noopener noreferrer';parent.append(anchor);text=text.slice(link[0].length);continue;}
        const bare=text.match(/^https?:\/\/[^\s<]+/i);
        if(bare){const anchor=document.createElement('a');anchor.href=bare[0];anchor.textContent=bare[0];anchor.target='_blank';anchor.rel='noopener noreferrer';parent.append(anchor);text=text.slice(bare[0].length);continue;}
        const marker=text.match(/^(\*\*|__|~~|`|\*|_)(?=\S)([\s\S]*?)(?<!\\)\1(?!\w)/);
        if(marker&&marker[2]){const element=document.createElement(marker[1]==='**'||marker[1]==='__'?'strong':marker[1]==='~~'?'del':marker[1]==='`'?'code':'em');parent.append(element);appendFormattedText(element,marker[2],depth+1);text=text.slice(marker[0].length);continue;}
        const next=text.search(/<(?:b|strong|i|em|u|s|del|sub|sup|mark|span)\b|\{color\s*:|\[[^\]]+\]\(https?:\/\/|https?:\/\/|(?:\*\*|__|~~|`|\*|_)(?=\S)/i);
        appendPlain(next<0?text.length:Math.max(next,1));
      }
    }
    function createChartNodes(spec){const values=(spec.values||[]).map(Number).filter(Number.isFinite).slice(0,20);const max=Math.max(...values,1);const svg=document.createElementNS('http://www.w3.org/2000/svg','svg');svg.setAttribute('xmlns','http://www.w3.org/2000/svg');svg.setAttribute('viewBox','0 0 720 420');svg.setAttribute('width','720');svg.setAttribute('height','420');svg.setAttribute('role','img');svg.setAttribute('aria-label',String(spec.title||'Chart'));const labels=Array.isArray(spec.labels)?spec.labels:[];const gap=12,chartLeft=36,chartRight=704,chartTop=28,chartBottom=350,slot=(chartRight-chartLeft)/values.length;if(spec.title){const title=document.createElementNS(svg.namespaceURI,'text');title.setAttribute('x','360');title.setAttribute('y','18');title.setAttribute('text-anchor','middle');title.setAttribute('font-size','14');title.setAttribute('fill','currentColor');title.textContent=String(spec.title);svg.append(title);}values.forEach((value,index)=>{const barWidth=Math.max(2,slot-gap),height=value/max*(chartBottom-chartTop);const rect=document.createElementNS(svg.namespaceURI,'rect');rect.setAttribute('x',String(chartLeft+index*slot+gap/2));rect.setAttribute('y',String(chartBottom-height));rect.setAttribute('width',String(barWidth));rect.setAttribute('height',String(height));rect.setAttribute('fill','#2563eb');svg.append(rect);if(labels[index]){const label=document.createElementNS(svg.namespaceURI,'text');label.setAttribute('x',String(chartLeft+index*slot+slot/2));label.setAttribute('y','382');label.setAttribute('text-anchor','middle');label.setAttribute('font-size','11');label.setAttribute('fill','currentColor');label.textContent=String(labels[index]);svg.append(label);}});const holder=document.createElement('button');holder.type='button';holder.className='rich-media';holder.title=spec.title||'Open chart';holder.setAttribute('aria-label',`Enlarge chart: ${String(spec.title||'Chart')}`);holder.append(svg);holder.addEventListener('click',()=>openChart(svg));const caption=spec.title?document.createElement('span'):null;if(caption)caption.textContent=String(spec.title)+' ';return{holder,caption};}
    function openChart(svg){openDownloadableMedia(svg,'chart',postJSON('/api/charts/stage',{svg:svg.outerHTML}));}
    function downloadedArtifact(kind,path){const notice=document.createElement('span');notice.className='downloaded-artifact';notice.append(document.createTextNode(`${kind[0].toUpperCase()+kind.slice(1)} downloaded at: `));const link=document.createElement('a');link.href='#';link.textContent=path;link.title='Open file location';link.addEventListener('click',async event=>{event.preventDefault();try{await postJSON('/api/open-location',{path});}catch(error){toast(error.message);}});notice.append(link);return notice;}
    function replaceArtifactInChat(token,kind,path){document.querySelectorAll('[data-artifact-token]').forEach(item=>{if(item.dataset.artifactToken!==token)return;if(item.closest('[data-react-assistant-reply="true"]')){document.dispatchEvent(new CustomEvent('tara:artifact-downloaded',{detail:{token,kind,path}}));return;}item.replaceWith(downloadedArtifact(kind,path));});}
    function showMediaLightbox(content){document.dispatchEvent(new CustomEvent('tara:media-lightbox-open',{detail:{content}}));}
    function openArtifact(token,kind,name){const viewer=document.createElement('div');viewer.className='chart-viewer';const url=`/api/artifacts/${token}`;let preview;if(kind==='image'){preview=document.createElement('img');preview.src=url;preview.alt=name;}else if(kind==='video'){preview=document.createElement('video');preview.src=url;preview.controls=true;preview.preload='metadata';}else if(kind==='audio'){preview=document.createElement('audio');preview.src=url;preview.controls=true;preview.preload='metadata';}else if(/\.pdf$/i.test(name)){preview=document.createElement('iframe');preview.src=url;preview.title=name;preview.style.cssText='width:min(88vw,1000px);height:78vh;border:0;background:#fff';}else if(/\.(txt|md|csv|json|xml|html?)$/i.test(name)){preview=document.createElement('iframe');preview.src=url;preview.title=name;preview.style.cssText='width:min(88vw,1000px);height:78vh;border:0;background:#fff';}else{preview=document.createElement('div');preview.className='artifact-preview-card';preview.textContent=`${name}\n\n${kind==='file'?'File':'Generated '+kind}`;}viewer.append(preview);const download=document.createElement('button');download.className='chart-download';download.textContent='Download';download.setAttribute('aria-label',`Download ${name}`);download.addEventListener('click',async event=>{event.stopPropagation();download.disabled=true;download.textContent='Saving…';try{const result=await postJSON(`/api/artifacts/download/${token}`,{});replaceArtifactInChat(token,kind,result.saved_to);preview.replaceWith(downloadedArtifact(kind,result.saved_to));download.textContent='Downloaded';download.title=result.saved_to;}catch(error){download.textContent='Download failed';download.title=error.message;download.disabled=false;}});viewer.append(download);showMediaLightbox(viewer);}
    function openMedia(node){if(node.tagName==='IMG'&&node.src.startsWith('data:image/svg+xml;base64,')){const token=node.alt.match(/tara-inline:([a-f0-9]{32})/i)?.[1];const getSvg=()=>new TextDecoder().decode(Uint8Array.from(atob(node.src.split(',')[1]||''),char=>char.charCodeAt(0)));let staged=token?postJSON('/api/charts/stage',{token,kind:'image'}).catch(()=>postJSON('/api/charts/stage',{svg:getSvg(),kind:'image'})):postJSON('/api/charts/stage',{svg:getSvg(),kind:'image'});openDownloadableMedia(node,'image',staged);return;}showMediaLightbox(node.cloneNode(true));}
    function openDownloadableMedia(node,kind,staged){const viewer=document.createElement('div');viewer.className='chart-viewer';viewer.append(node.cloneNode(true));const download=document.createElement('button');download.className='chart-download';download.textContent='Preparing download…';download.disabled=true;download.setAttribute('aria-label',kind==='image'?'Download image':'Download chart');download.addEventListener('click',async event=>{event.stopPropagation();if(download.disabled)return;download.disabled=true;download.textContent='Saving…';try{const response=await fetch(download.dataset.url,{cache:'no-store'});const result=await response.json();if(!response.ok)throw new Error(result.error||'Download failed.');download.textContent=`Saved to ${result.saved_to}`;download.title=result.saved_to;}catch(error){download.textContent='Download unavailable';download.title=error.message;}finally{download.disabled=false;}});viewer.append(download);showMediaLightbox(viewer);staged.then(result=>{download.dataset.url=result.download_url;download.disabled=false;download.textContent=kind==='image'?'Download image':'Download chart';}).catch(error=>{download.textContent='Download unavailable';download.title=error.message||`Tara could not prepare this ${kind} for download.`;});}
    async function postJSON(url, data) {
      const response = await fetch(url, {method: 'POST', headers: {'Content-Type':'application/json'}, body: JSON.stringify(data)});
      const body = await response.json();
      if (!response.ok) { const error=new Error(body.error || 'The request could not be completed.');error.status=response.status;error.data=body;throw error; }
      return body;
    }
    function showChatWorkspace() {
      document.dispatchEvent(new CustomEvent('tara:workspace-show-chat'));
      setSidebarMode('chat');
      setWorkspaceTitle('Chat with Tara');
      setWorkspaceSubtitle('Your conversation is saved locally');
      setMainNav('navHome');
    }
    function showVideoWorkspace() {
      setSidebarMode('video');
      setMainNav('navVideo');
      const conversation=conversationItems.find(item=>item.id===activeConversationId);
      document.dispatchEvent(new CustomEvent('tara:open-video-studio',{detail:{view:'category-videos',newProject:conversation?.kind!=='video',conversationId:conversation?.kind==='video'?activeConversationId:'',conversationTitle:conversation?.title||''}}));
    }
    function setSidebarMode(mode) {
      document.dispatchEvent(new CustomEvent('tara:workspace-sidebar-mode',{detail:{mode}}));
    }
    function renderConversationList() {
      const chatList=document.getElementById('conversationList');
      const videoLists=Array.from(document.querySelectorAll('#videoSidebarContent [id^="videoConversationList-"]'));
      const legacyVideoList=document.getElementById('videoConversationList');
      if(!videoLists.length&&legacyVideoList)videoLists.push(legacyVideoList);
      const lists=[chatList,...videoLists].filter(Boolean);
      for(const list of lists){
        const isVideo=list!==chatList;
        const state={conversations:conversationItems.filter(item=>isVideo?item.kind==='video':item.kind!=='video'),activeId:activeConversationId,workingIds:Array.from(workingConversationIds)};
        list.dataset.conversationState=JSON.stringify(state);
        list.dispatchEvent(new CustomEvent('tara:conversation-list-state',{detail:state,bubbles:true}));
      }
    }
    function findConversation(id){return conversationItems.find(item=>item.id===String(id||''));}
    listen(document, 'tara:conversation-row-open',event=>{const conversation=findConversation(event.detail?.id)||event.detail?.conversation;if(!conversation)return;if(!findConversation(conversation.id))conversationItems=[conversation,...conversationItems];activateConversation(conversation.id);});
    listen(document, 'tara:conversation-deleted',async event=>{
      const {id,wasActive,temporaryArtifactsRemoved,title,refreshComplete}=event.detail||{};
      if(!id)return;
      if(wasActive){activeConversationId=crypto.randomUUID().replaceAll('-','');renderConversationList();showChatWorkspace();clearChatMessages();inputEl.focus();}
      try{await refreshConversations();refreshComplete?.resolve?.();}
      catch(error){refreshComplete?.reject?.(error instanceof Error?error:new Error(String(error)));return;}
      toast(temporaryArtifactsRemoved?`Deleted “${title}”. Removed ${temporaryArtifactsRemoved} temporary file${temporaryArtifactsRemoved===1?'':'s'}.`:`Deleted “${title}”.`);
    });
    listen(document, 'tara:conversation-renamed',event=>{
      const {id,title,kind,active}=event.detail||{};
      const conversation=findConversation(id);
      if(conversation){conversation.title=title;renderConversationList();}
      if(active&&id===activeConversationId)setWorkspaceTitle(`${kind==='video'?'Video studio':'Chat with Tara'} · ${title}`);
    });
    listen(document, 'tara:conversation-rename-submit',event=>{const conversation=findConversation(event.detail?.id);if(conversation)saveConversationName(conversation,event.detail.title,event.detail.input,event.detail.save);});
    function setConversationWorking(conversationId,working){
      if(working){
        workingConversationIds.add(conversationId);
        if(!conversationItems.some(item=>item.id===conversationId)){
          conversationItems.unshift({id:conversationId,title:'New Chat',message_count:0,_workingPlaceholder:true});
        }
      }else{
        workingConversationIds.delete(conversationId);
        conversationItems=conversationItems.filter(item=>!(item.id===conversationId&&item._workingPlaceholder));
      }
      renderConversationList();
    }
    async function saveConversationName(conversation,title,input,save){
      if(!title||!input||!save)return;
      save.disabled=true;
      try{
        const data=await postJSON('/api/conversations/rename',{id:conversation.id,title});
        conversation.title=data.conversation.title;
        if(conversation.id===activeConversationId)setWorkspaceTitle(`${conversation.kind==='video'?'Video studio':'Chat with Tara'} · ${conversation.title}`);
        renderConversationList();toast(`Renamed to “${conversation.title}”.`);
      }catch(error){
        save.disabled=false;
        if(error.data?.duplicate_title){
          const choice=await chooseConversationConflict(error.data.existing_title||title);
          if(choice==='merge'){
            try{
              const merged=await postJSON('/api/conversations/merge',{source_id:conversation.id,target_id:error.data.existing_conversation_id});
              await refreshConversations();
              if(activeConversationId===conversation.id){activeConversationId=merged.conversation.id;renderConversationList();setWorkspaceTitle(`Chat with Tara · ${merged.conversation.title}`);clearChatMessages();await loadHistory(activeConversationId);}
              toast(`Merged the conversations into “${merged.conversation.title}”.`);
            }catch(mergeError){toast(mergeError.message);}
          }else if(choice==='rename'){
            input.focus();input.select();save.disabled=false;toast('Enter a different conversation name.');
          }else renderConversationList();
        }else toast(error.message);
      }
    }
    async function refreshConversations() {
      let data;
      if(document.querySelector('[data-react-conversation-list="true"]')){
        data=await new Promise((resolve,reject)=>document.dispatchEvent(new CustomEvent('tara:conversation-list-load-request',{detail:{resolve,reject}})));
      }else{
        const response=await fetch('/api/conversations',{cache:'no-store'});data=await response.json();
        if(!response.ok)throw new Error(data.error||'Could not load saved conversations.');
      }
      conversationItems=data.conversations||[];renderConversationList();
      const active=conversationItems.find(item=>item.id===activeConversationId);
      if(active&&active.message_count)setWorkspaceTitle(`${active.kind==='video'?'Video studio':'Chat with Tara'} · ${active.title}`);
    }
    async function refreshActiveConversationHistory() {
      await refreshConversations();
      const active=conversationItems.find(item=>item.id===activeConversationId);
      if(active?.message_count){clearChatMessages();await loadHistory(activeConversationId);return;}
      if(!active&&conversationItems.length){
        activeConversationId=conversationItems[0].id;clearChatMessages();await loadHistory(activeConversationId);return;
      }
      activeTurnPair=null;
      messagesEl.querySelectorAll('.turn-delete').forEach(button=>button.disabled=false);
    }
    function waitForReactConversationList() {
      const list=document.getElementById('conversationList');
      if(list?.dataset.reactConversationList==='true')return Promise.resolve(true);
      return new Promise(resolve=>{
        let finished=false;
        const done=ready=>{
          if(finished)return;
          finished=true;
          clearTimeout(timeout);
          document.removeEventListener('tara:conversation-list-ready',onReady);
          resolve(ready);
        };
        const onReady=event=>{
          if(event.detail?.id==='conversationList')done(true);
        };
        const timeout=setTimeout(()=>done(false),3000);
        listen(document, 'tara:conversation-list-ready',onReady);
        // Close the check/listen race if React completed between the first
        // marker check and listener registration.
        if(list?.dataset.reactConversationList==='true')done(true);
      });
    }
    async function syncActiveUser(userId) {
      if(!userId || activeUserId===userId)return;
      const firstUser=activeUserId===null;
      activeUserId=userId;
      if(firstUser)return;
      await refreshConversations();
      activeConversationId=conversationItems[0]?.id||crypto.randomUUID().replaceAll('-','');
      clearChatMessages();
      if(conversationItems.length)await loadHistory(activeConversationId);
    }
    function clearChatMessages() {
      activeTurnPair=null;
      for(const child of Array.from(messagesEl.children))if(child.id!=='conversationHistoryMount')child.remove();
      document.getElementById('conversationHistoryMount')?.dispatchEvent(new CustomEvent('tara:conversation-history-clear'));
      setWelcomeVisible(true);chatScroll.scrollTop=0;syncConversationNavigator();
    }
    listen(document, 'tara:conversation-history-cleared',syncConversationNavigator);
    async function activateConversation(conversationId) {
      if(busy){toast('Wait for the current reply to finish before switching chats.');return;}
      const item=conversationItems.find(row=>row.id===conversationId);
      activeConversationId=conversationId;clearChatMessages();renderConversationList();
      if(item?.kind==='video'){showVideoWorkspace();return;}
      showChatWorkspace();
      setWorkspaceTitle(item?.title&&item.message_count?'Chat with Tara · '+item.title:'Chat with Tara');
      try{await loadHistory(conversationId);}catch(error){toast(error.message);}
      inputEl.focus();
    }
    async function startNewChat(){
      if(busy){toast('Wait for the current reply to finish before starting a new chat.');return;}
      activeConversationId=crypto.randomUUID().replaceAll('-','');
      renderConversationList();showChatWorkspace();clearChatMessages();inputEl.focus();
    }
    listen(document, 'tara:new-chat-request',startNewChat);
    const videoProjectController=createVideoProjects({document, fetch:window.fetch.bind(window), postJSON, ensureConversation:ensureVideoConversation, confirmAction});
    videoProjectController.bind();
    async function startChatTurn(payload) {
      if(!document.querySelector('[data-react-chat-job-poller="true"]'))return postJSON('/api/turn',payload);
      return new Promise((resolve,reject)=>document.dispatchEvent(new CustomEvent('tara:chat-turn-start-request',{detail:{payload,resolve,reject}})));
    }
    async function sendText(text, attachments = []) {
      text = text.trim(); if (!text && !attachments.length) return;
      if (busy && activeJobId) {
        if(attachments.length){toast('Wait for the current reply to finish before sending attachments.');return;}
        const speakReply=voiceDraftPending;voiceDraftPending=false;
        await makeMessage('user', text);
        syncConversationNavigator();
        if (activeAssistant) addWork(activeAssistant, `You added: ${text}`);
        let continuationAssistant=null;
        try{
          const result=await postJSON('/api/interrupt',{job_id:activeJobId,text,conversation_id:activeConversationId,speak_reply:speakReply});
          if(result.job_id){
            const assistant=await makeMessage('assistant');continuationAssistant=assistant;activeAssistant=assistant;activeJobId=result.job_id;
            const workingConversationId=activeConversationId;setConversationWorking(workingConversationId,true);
            await flushPendingDirections(result.job_id);await followJob(result.job_id,assistant);
            busy=false;activeJobId=null;activeAssistant=null;setConversationWorking(workingConversationId,false);
            await refreshActiveConversationHistory();
          }
        }catch(error){if(continuationAssistant)revealAssistantMessageControls(continuationAssistant);toast(error.message);}
        return;
      }
      if (busy && turnStarting) {
        if(attachments.length){toast('Wait for Tara’s reply to start before sending attachments.');return;}
        voiceDraftPending=false;
        await makeMessage('user',text);syncConversationNavigator();pendingDirections.push(text);
        return;
      }
      // A stale busy flag without a live or starting job must never swallow a
      // message into a direction queue that no turn can consume.
      if(busy&&!activeJobId){busy=false;transcribingAudio=false;}
      await loadPreferences().catch(() => {});
      conversationMergedDuringTurn=false;
      cancelRequested=false;
      busy = true; turnStarting=true; setSendButtonDisabled(false);
      updateVoiceHint();
      activeTurnPair=await makeTurnPair();
      await makeMessage('user', text, attachments);
      const assistant = await makeMessage('assistant');
      syncConversationNavigator();
      activeAssistant = assistant;
      setWorkStatus(assistant, 'Tara is thinking…');
      let workingConversationId=null;
      try {
        const speakReply=voiceDraftPending;
        voiceDraftPending=false;
        const encodedAttachments=await Promise.all(attachments.map(async file=>({name:file.name,mime_type:file.type,data_base64:await fileToBase64(file)})));
        const started = await startChatTurn({text,conversation_id:activeConversationId,speak_reply:speakReply,attachments:encodedAttachments});
        turnStarting=false;
        activeConversationId=started.conversation_id||activeConversationId;
        const {job_id}=started;
        await loadPreferences().catch(() => {});
        activeJobId = job_id;
        syncSendButton();
        if(cancelRequested) await postJSON('/api/turn/cancel',{job_id}).catch(error=>toast(error.message));
        workingConversationId=activeConversationId;
        setConversationWorking(workingConversationId,true);
        await flushPendingDirections(job_id);
        await followJob(job_id, assistant);
      } catch (error) {
        assistant._turnFailed=true;
        setAssistantReplyText(assistant._reply,error.message);
        setWorkStatus(assistant, 'Tara could not finish this turn.');
        revealAssistantMessageControls(assistant);
      } finally {
        if(workingConversationId)setConversationWorking(workingConversationId,false);
        busy = false; turnStarting=false; activeJobId = null; activeAssistant = null; cancelRequested=false; setSendButtonDisabled(false); inputEl.focus(); updateVoiceHint();
        if(!assistant._turnFailed)refreshActiveConversationHistory().catch(error=>toast(error.message));
      }
    }
    async function flushPendingDirections(jobId) {
      for (const direction of pendingDirections.splice(0)) {
        await postJSON('/api/interrupt', {job_id:jobId, text:direction}).catch(error => toast(error.message));
      }
    }
    async function followJob(jobId, bubble) {
      let cursor = 0, done = false, replyShown = false;
      const generation = ++pollGeneration;
      const startedAt = Date.now();
      let measuredDuration = null;
      let activity = 'Tara is thinking';
      const updateActivity = value => {activity=value;setWorkRun(bubble,true,activity,startedAt);};
      setWorkRun(bubble,true,activity,startedAt);
      try {
        while (!done && generation === pollGeneration) {
          let data;
          if(document.querySelector('[data-react-chat-job-poller="true"]')){
            data=await new Promise((resolve,reject)=>document.dispatchEvent(new CustomEvent('tara:chat-job-poll-request',{detail:{jobId,cursor,resolve,reject}})));
          }else{
            const response = await fetch(`/api/jobs/${jobId}?cursor=${cursor}`, {cache:'no-store'});
            data = await response.json();
            if (!response.ok) throw new Error(data.error || 'Lost the connection to Tara.');
          }
          cursor = data.cursor;
          for (const event of data.events) {
            if (event.type === 'thinking') updateActivity('Tara is thinking');
            if (event.type === 'speech_error') { addWork(bubble,event.text); updateActivity('Tara finished replying'); }
            if (event.type === 'delta') { setAssistantReplyText(bubble._reply,bubble._reply.textContent+(event.text||'')); replyShown = true; updateActivity('Tara is replying'); scrollToBottom(); }
            if (event.type === 'reset_reply') { setAssistantReplyText(bubble._reply,''); replyShown = false; }
            if (event.type === 'direction_queued') { addWork(bubble, event.text); updateActivity('Tara is adjusting to your update'); }
            if (event.type === 'direction_received') { addWork(bubble, event.text); updateActivity('Tara is adjusting to your update'); }
            if (event.type === 'tool_start') {
              let nextActivity = 'Tara is working';
              if(event.tool==='web_search'){
                nextActivity = 'Tara is searching the web';
              } else if(event.tool==='web_fetch') {
                nextActivity = 'Tara is reading a web page';
              }
              updateActivity(nextActivity);
              addToolProgress(bubble,event);
            }
            if(event.type==='tool_skipped')addToolProgress(bubble,event);
            if(event.type==='tool_result'&&event.result&&(event.tool==='web_search'||event.tool==='web_fetch')){
              addToolProgress(bubble,event);
              updateActivity('Tara is processing the web results');
            }
            if (event.type === 'summary') {
              addWork(bubble, event.text);
              if(Number.isFinite(Number(event.duration_seconds))&&Number(event.duration_seconds)>0){measuredDuration=Number(event.duration_seconds);setWorkDuration(bubble,measuredDuration);}
            }
            if (event.type === 'confirmation') { updateActivity('Waiting for your confirmation'); showConfirmation(jobId, event, bubble); }
            if (event.type === 'conversation_merged') { activeConversationId=event.conversation_id;conversationMergedDuringTurn=true; }
            if (event.type === 'reply') {
              updateActivity('Tara replied');
              revealReply(bubble, event.text || '');
              replyShown = true;
            }
            if (event.type === 'error') {
              bubble._turnFailed=true;
              setAssistantReplyText(bubble._reply,event.text);
              setWorkStatus(bubble, event.text ? `Tara couldn't complete the request: ${event.text}` : 'Tara hit a problem.');
              setWorkDuration(bubble,measuredDuration??(Date.now()-startedAt)/1000);
              setWorkOpen(bubble,true);
              done = true;
              if (activeJobId === jobId) activeJobId = null;
            }
            if (event.type === 'cancelled') {
              if (!replyShown) setAssistantReplyText(bubble._reply,event.text);
              setWorkStatus(bubble, 'Turn stopped.'); setWorkDuration(bubble,measuredDuration??(Date.now()-startedAt)/1000); setWorkOpen(bubble,false); done = true;
              if (activeJobId === jobId) activeJobId = null;
            }
            if (event.type === 'complete') {
              setWorkStatus(bubble, 'Reply complete.'); setWorkDuration(bubble,measuredDuration??(Date.now()-startedAt)/1000); setWorkOpen(bubble,false); done = true;
              if (activeJobId === jobId) activeJobId = null;
              loadMemories().catch(() => {});
            }
          }
          if (!done) await new Promise(resolve => setTimeout(resolve, 350));
        }
        if(conversationMergedDuringTurn){conversationMergedDuringTurn=false;clearChatMessages();await loadHistory(activeConversationId);}
      } catch(error) {
        if (activeJobId === jobId) activeJobId = null;
        throw error;
      } finally { setWorkRun(bubble,false,activity,startedAt);setWorkDuration(bubble,measuredDuration??(Date.now()-startedAt)/1000);revealAssistantMessageControls(bubble); }
    }
    function showConfirmation(jobId, event, bubble) {
      const host = document.createElement('div');
      bubble.querySelector('.message-content').append(host);
      document.dispatchEvent(new CustomEvent('tara:tool-approval-request', {detail:{
        host,
        question:event.question,
        alwaysLabel:event.approval_disabled?'Re-enable & allow':'Always allow this',
        alwaysDecision:event.approval_disabled?'reenable':'always',
        allowAlways:event.allow_always !== false,
        answer:async decision=>{try{await postJSON('/api/confirm',{confirmation_id:event.confirmation_id,decision});}catch(error){toast(error.message);}finally{host.remove();}}
      }}));
      scrollToBottom();
    }
    let loadedMemoryData={facts:[],recent_actions:[]};
    async function loadMemories() {
      const response = await fetch('/api/memory', {cache:'no-store'});
      const data = await response.json();
      if (!response.ok) throw new Error(data.error || 'Could not load Tara’s memory.');
      loadedMemoryData=data;
      const records=document.getElementById('memoryRecords');
      records.dataset.memoryState=JSON.stringify(data);
      records.dispatchEvent(new CustomEvent('tara:memory-records-state',{detail:data}));
    }
    function exportMemorySection(section){
      const records=loadedMemoryData[section]||[];if(!records.length){toast('There is nothing to export.');return;}
      const now=new Date().toISOString().slice(0,10);const filename=section==='facts'?`tara-saved-facts-${now}.json`:`tara-recent-actions-${now}.json`;
      const blob=new Blob([JSON.stringify(records,null,2)+'\n'],{type:'application/json'});const url=URL.createObjectURL(blob);const link=document.createElement('a');link.href=url;link.download=filename;document.body.append(link);link.click();link.remove();setTimeout(()=>URL.revokeObjectURL(url),2000);
    }
    const memoryRecords=document.getElementById('memoryRecords');
    memoryRecords.addEventListener('tara:memory-record-action',async event=>{
      const {action,id,fact,section}=event.detail||{};
      if(action==='export'){exportMemorySection(section);return;}
      const finish=(ok,message='')=>memoryRecords.dispatchEvent(new CustomEvent('tara:memory-record-action-result',{detail:{action,id,ok,message}}));
      try{
        if(action==='edit'){
          await postJSON('/api/memory/edit',{id,fact});
          await loadMemories();toast('Remembered fact updated.');finish(true,'Remembered fact updated.');return;
        }
        if(action==='delete-fact'){
          if(!await confirmAction('Delete this remembered fact?')){finish(false);return;}
          const response=await fetch(`/api/memory/${encodeURIComponent(id)}`,{method:'DELETE'});
          const result=await response.json();if(!response.ok)throw new Error(result.error||'Could not delete this fact.');
          await loadMemories();toast('Remembered fact deleted.');finish(true,'Remembered fact deleted.');return;
        }
        if(action==='delete-action'){
          if(!await confirmAction('Delete this recent action?','This removes the saved action details and keeps the conversation message and reply.')){finish(false);return;}
          const response=await fetch(`/api/memory/actions/${encodeURIComponent(id)}`,{method:'DELETE'});
          const result=await response.json();if(!response.ok)throw new Error(result.error||'Could not delete this recent action.');
          await loadMemories();toast('Recent action deleted.');finish(true,'Recent action deleted.');return;
        }
      }catch(error){toast(error.message);finish(false,error.message);}
    });
    listen(document, 'tara:memory-open-request', async () => {
      document.dispatchEvent(new CustomEvent('tara:workspace-show-memory'));
      setWorkspaceTitle('What Tara remembers');
      setWorkspaceSubtitle('Review and manage Tara’s saved memories');
      setMainNav('');
      try { await loadMemories(); } catch (error) { toast(error.message); }
    });
    listen(document, 'tara:memory-close-request', () => {
      setWorkspaceTitle('Chat with Tara');
      setWorkspaceSubtitle('Your conversation is saved locally');
      setMainNav('navHome');
    });
    const memoryComposer=document.getElementById('memoryComposer');
    memoryComposer.addEventListener('tara:memory-add', async event => {
      const fact=String(event.detail?.fact||'').trim();if(!fact)return;
      try {
        await postJSON('/api/memory', {fact});
        await loadMemories(); toast('Saved to Tara’s local memory.');
        const EventConstructor=document.defaultView.CustomEvent;
        memoryComposer.dispatchEvent(new EventConstructor('tara:memory-add-result',{detail:{ok:true,message:'Saved to Tara’s local memory.'}}));
      } catch (error) {
        toast(error.message);
        const EventConstructor=document.defaultView.CustomEvent;
        memoryComposer.dispatchEvent(new EventConstructor('tara:memory-add-result',{detail:{ok:false,message:error.message}}));
      }
    });
    function renderContextWindowSettings(data) {
      const options=Array.isArray(data.context_window_options)&&data.context_window_options.length
        ? data.context_window_options : [8192,16384,32768,65536,131072,262144];
      const renderedOptions=[];
      for(const raw of options){
        const value=Number(raw);if(!Number.isFinite(value)||value<=0)continue;
        const amount=value/1024;
        const label=Number.isInteger(amount)?`${amount}K tokens`:`${value.toLocaleString()} tokens`;
        renderedOptions.push({value:String(value),label});
      }
      const contextWindow=String(data.context_window||options[options.length-1]||262144);
      const limit=Number(data.context_window_model_limit);
      const modelSupport=Number.isFinite(limit)&&limit>0
        ? `${data.model||'Active model'} declares a maximum context window of ${limit.toLocaleString()} tokens. Tara remembers your preferred size and applies the largest supported value for each selected model.`
        : `Tara could not read ${data.model||'the active model'}’s context limit. Choices remain available, and Ollama/model limits still apply.`;
      const section=document.getElementById('chatContextSettings');
      const historyLimit=String(data.conversation_history_limit||'all');
      const detail={options:renderedOptions,contextWindow,historyLimit,modelSupport,saving:false};
      if(section.dataset.reactChatContext==='true'){
        section.dispatchEvent(new CustomEvent('tara:chat-context-state',{detail}));
      }else{
        const select=document.getElementById('contextWindowSelect');
        select.replaceChildren(...renderedOptions.map(option=>new Option(option.label,option.value)));
        select.value=contextWindow;
        document.getElementById('conversationHistorySelect').value=historyLimit;
        document.getElementById('contextWindowModelSupport').textContent=modelSupport;
      }
    }
    function setVoiceInputModeControl(mode, disabled, hint) {
      const control = document.getElementById('voiceInputModeControl');
      const select = document.getElementById('voiceInputModeSelect');
      const note = document.getElementById('voiceInputModeHint');
      if (!control || !select || !note) return;
      const detail = {mode:mode==='open'?'open':'profiles',disabled:Boolean(disabled),hint:String(hint||''),saving:false};
      if (control.dataset.reactVoiceInputMode === 'true') {
        control.dispatchEvent(new CustomEvent('tara:voice-mode-state', {detail}));
      } else {
        select.value = detail.mode;
        select.disabled = detail.disabled;
        note.textContent = detail.hint;
      }
    }
    function setSpeechOutputModeControl(mode, saving = false) {
      const control = document.getElementById('speechOutputSettings');
      const select = document.getElementById('speechOutputModeSelect');
      if (!control || !select) return;
      const detail = {mode:mode==='voice_only'?'voice_only':'always',saving:Boolean(saving)};
      if (control.dataset.reactSpeechOutputMode === 'true') {
        control.dispatchEvent(new CustomEvent('tara:speech-output-state', {detail}));
      } else {
        select.value = detail.mode;
        select.disabled = detail.saving;
      }
    }
    async function loadSettings() {
      const response = await fetch('/api/settings', {cache:'no-store'});
      const data = await response.json();
      if (!response.ok) throw new Error(data.error || 'Could not load Tara’s settings.');
      loadedSettings = data;
      setThemeControlValue(String(data.theme||'system'));
      setSpeechOutputModeControl(String(data.speech_output_mode||'always'));
      renderContextWindowSettings(data);
      renderChatModelPicker(data.ai_model_capabilities || {capabilities:[]}, data.model || '');
      renderModelSetup(data.model_setup || {}, data.ai_model_capabilities || {});
      const outputDirectories=data.output_directories||{};
      const directoriesForm=document.getElementById('outputDirectoriesForm');
      if(directoriesForm?.dataset.reactOutputDirectories==='true'){
        directoriesForm.dispatchEvent(new CustomEvent('tara:output-directories-state',{detail:{directories:outputDirectories,imageGenerationUrl:data.image_generation_url||'http://127.0.0.1:7860'}}));
      }else{
        for(const [key,id] of Object.entries({images:'outputImages',videos:'outputVideos',audio:'outputAudio',text:'outputText',word:'outputWord',excel:'outputExcel'})){
          const input=document.getElementById(id);if(input)input.value=outputDirectories[key]||'';
        }
        const imageUrl=document.getElementById('imageGenerationUrl');if(imageUrl)imageUrl.value=data.image_generation_url||'http://127.0.0.1:7860';
      }
      const languages = data.languages || {};
      const model = data.speaker_model || {};
      const profiles = data.speaker_profiles || [];
      renderModelCapabilities(data.ai_model_capabilities || {capabilities:[],models:[]});
      try { await loadModelDiscovery(); }
      catch(error) { document.getElementById('modelDiscoveryControls')?.dispatchEvent(new CustomEvent('tara:model-discovery-action-result',{detail:{error:`Could not load model discovery status. ${error.message}`}})); }
      setVoiceInputModeControl(data.voice_input_mode,!Boolean(data.admin?.configured),data.voice_input_mode==='open'
        ? 'Open mode: microphone input is transcribed locally without matching an enrolled speaker profile.'
        : 'Profile mode: voice input is accepted only after it matches an enrolled speaker profile.');
      const speakerModelForm = document.getElementById('speakerModelForm');
      if (speakerModelForm) {
        speakerModelForm.dataset.modelPath = model.model_path || '';
        const enrolled = profiles.some(profile=>profile.enrolled || (profile.pending_languages||[]).length>0);
        speakerModelForm.dispatchEvent(new CustomEvent('tara:speaker-model-state', {detail:{modelPath:model.model_path||'',locked:enrolled}}));
      }

      const allVoices = data.voices || [];
      const voiceMount = document.getElementById('voiceLibrarySettings');
      if (voiceMount) {
        voiceMount.dispatchEvent(new CustomEvent('tara:voice-library-state', {detail:{voices:allVoices,selectedVoice:data.selected_voice||''}}));
      }

      const appLocation=data.application_location||'the Tara installation folder on this Mac';
      const runtimePackagePath=data.runtime_package_path||'Tara’s local runtime folder';
      const pythonVersion=data.python_runtime_version||'3.14';
      const pythonCommand=`python${pythonVersion}`;
      const modelDirectory=data.model_directory||'Tara’s local model folder';
      const installationNote=`Tara is installed at: ${appLocation}.\nVoice packages: ${runtimePackagePath}.\nSpeaker models: ${modelDirectory}.`;
      const legacyInstallationNote=document.getElementById('installationPathNote');
      if(legacyInstallationNote)legacyInstallationNote.textContent=installationNote;
      const software=data.software_readiness||{};
      const provider=software.local_model_provider||{};
      const media=software.media_tools||{};
      const videoRuntime=software.video_runtime||{};
      const videoFiles=software.video_model_files||{};
      const isWindows=data.platform==='win32';
      const providerInstructions=isWindows
        ? 'Choose a local model provider:\n\nOllama:\n1. Install Ollama for Windows from https://ollama.com/download/windows.\n2. Open Ollama from the Start menu.\n3. In Tara, open Settings → AI models and install a compatible model.\n\nllama.cpp:\nThe tested llama.cpp Windows runtime is not bundled in this Windows Tara build yet. Use Ollama for now.\n\nThen select the model in Tara’s AI model settings.'
        : 'Choose one local model provider:\n\nOllama:\n1. Install Ollama for Mac from https://ollama.com/download/mac.\n2. Open Ollama.\n3. In Tara, open Settings → AI models and install a compatible model.\n\nllama.cpp:\n1. Tara includes the llama.cpp runtime in its supported Mac app build.\n2. In Tara, open the Model Library and install a compatible GGUF model.\n\nThen select the model in Tara’s AI model settings.';
      const mediaInstructions=isWindows
        ? '1. Open the Windows builds linked from https://ffmpeg.org/download.html (gyan.dev).\n2. Download and extract an essentials or full build.\n3. Add its bin folder, containing ffmpeg.exe and ffprobe.exe, to your Windows PATH.\n4. Open a new PowerShell window and run:\n\nffmpeg -version\nffprobe -version\n\n5. Restart Tara.'
        : 'Install FFmpeg and FFprobe with Homebrew:\n\nbrew install ffmpeg\n\nIf Homebrew is not installed, get it from https://brew.sh first. Check both commands with:\n\nffmpeg -version\nffprobe -version\n\nThen restart Tara.';
      const speakerRuntimeInstructions=isWindows
        ? `1. Quit Tara.\n2. Open PowerShell.\n3. Confirm Python ${pythonVersion} is available: py -3.14 --version\n4. Install the local speaker packages into Tara’s runtime folder:\n\npy -3.14 -m pip install --upgrade --target "${runtimePackagePath}" sherpa-onnx sherpa-onnx-bin numpy\n\n5. Start Tara again.`
        : `1. Quit Tara.\n2. Open Terminal.\n3. Confirm Python ${pythonVersion} is available: ${pythonCommand} --version\n4. Install the local speaker packages into Tara’s runtime folder:\n\n${pythonCommand} -m pip install --upgrade --target "${runtimePackagePath}" sherpa-onnx sherpa-onnx-bin numpy\n\n5. Start Tara again.`;
      const requirements = [
        {key:'local-model-provider',category:'Chat and local AI',label:'Local model provider · Ollama or llama.cpp',ready:Boolean(provider.ready),readyText:`Ready · ${provider.provider||'local provider'}`,missingText:'Install or select a local provider and model',instructions:providerInstructions},
        {key:'media-tools',category:'Media',label:'FFmpeg and FFprobe',ready:Boolean(media.ready),readyText:'Installed locally',missingText:'Needed for media inspection and processing',instructions:mediaInstructions},
        {key:'speaker-runtime',category:'Voice speaker matching',label:'Speaker-matching runtime · sherpa-onnx and NumPy',ready:Boolean(model.runtime_available&&model.numpy_available),readyText:'Installed locally',missingText:'Needed for speaker enrollment and matching',instructions:speakerRuntimeInstructions},
        {key:'speaker-model',category:'Voice speaker matching',label:'Speaker embedding model · ONNX',ready:Boolean(model.model_available),readyText:'Local model selected',missingText:'Choose a local ONNX model',instructions:`1. Download the speaker model:\nhttps://github.com/k2-fsa/sherpa-onnx/releases/download/speaker-recongition-models/3dspeaker_speech_eres2net_base_sv_zh-cn_3dspeaker_16k.onnx\n\n2. In Tara, open Settings → Overview → Speaker Profiles.\n3. Select the downloaded .onnx file as the local speaker model.`},
        {key:'mlx-runtime',category:'Local video generation',label:isWindows?'Local video runtime · LTX':'MLX video runtime · LTX',ready:!isWindows&&Boolean(videoRuntime.ready),unavailable:isWindows,readyText:'Installed locally',missingText:isWindows?'Not available in the Windows Tara build':'Needed for local AI video generation',instructions:isWindows?'Local video generation is not available in the current Windows Tara build. MLX is a macOS runtime, and Tara’s Windows LTX runtime is not implemented yet. No Windows software installation is required for this capability at this time.': 'Tara does not install the MLX runtime automatically. To set it up:\n\n1. Install uv using https://docs.astral.sh/uv/getting-started/installation/.\n2. In Terminal, run:\n\ngit clone https://github.com/dgrauet/ltx-2-mlx.git "$HOME/.tara/runtime/ltx-2-mlx-src"\ncd "$HOME/.tara/runtime/ltx-2-mlx-src"\nuv sync --all-extras\n\n3. Confirm this command exists:\n$HOME/.tara/runtime/ltx-2-mlx-src/.venv/bin/ltx-2-mlx\n\n4. Restart Tara and check this readiness item again.'},
        {key:'video-model-files',category:'Local video generation',label:'LTX model files and text encoder',ready:!isWindows&&Boolean(videoFiles.ready),unavailable:isWindows,readyText:'Model files and text encoder available',missingText:isWindows?'Not used by the current Windows Tara build':'Download a compatible LTX model pack',instructions:isWindows?'Tara’s Windows build does not currently run the LTX video workflow. These files are not needed on Windows.': '1. In Tara, open Settings → AI models → Model Library.\n2. Find a compatible LTX video model and download its model pack and required text encoder.\n3. Review and accept the model terms in Tara before generating.'},
      ];
      const readinessData={
        requirements,
        summary:`You can start using ready features and set up other capabilities later. Select any item for setup steps.`,
        installationNote,
      };
      const readinessPanel=document.getElementById('voiceReadinessSettings');
      if(readinessPanel.dataset.reactVoiceReadiness==='true'){
        readinessPanel.dispatchEvent(new CustomEvent('tara:voice-readiness-state',{detail:readinessData}));
      }else{
        const readiness=document.getElementById('readinessList');readiness.replaceChildren();
        let previousCategory='';
        for(const item of requirements){
          if(item.category!==previousCategory){const groupHeading=document.createElement('h4');groupHeading.className='readiness-category';groupHeading.textContent=item.category;readiness.append(groupHeading);previousCategory=item.category;}
          const row=document.createElement('div');row.className=`readiness-item${item.ready?' ready':' blocked'}`;
          const header=document.createElement('button');header.type='button';header.className='readiness-header';header.setAttribute('aria-expanded','false');
          const icon=document.createElement('span');icon.className='readiness-icon';icon.textContent=item.ready?'✓':'!';
          const title=document.createElement('span');title.className='readiness-label';title.textContent=item.label;
          const state=document.createElement('span');state.className='readiness-state';state.textContent=item.ready?item.readyText:item.missingText;
          const details=document.createElement('div');details.className='readiness-details';
          const copyRow=document.createElement('div');copyRow.className='readiness-copy-row';
          const copyButton=document.createElement('button');copyButton.type='button';copyButton.className='readiness-copy';copyButton.title='Copy instructions';copyButton.setAttribute('aria-label',`Copy ${item.label} instructions`);
          copyButton.innerHTML='<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><rect x="8" y="8" width="12" height="13" rx="2"/><path d="M16 8V5a2 2 0 0 0-2-2H5a2 2 0 0 0-2 2v10a2 2 0 0 0 2 2h3"/></svg>';
          const instructions=document.createElement('div');instructions.className='readiness-instructions-text';instructions.textContent=item.instructions;
          copyButton.addEventListener('click',async event=>{
            event.stopPropagation();
            try{await postJSON('/api/clipboard',{text:instructions.textContent});toast('Instructions copied.');}
            catch(error){const field=document.createElement('textarea');field.value=instructions.textContent;field.style.position='fixed';field.style.opacity='0';document.body.append(field);field.focus();field.select();let copied=false;try{copied=document.execCommand('copy');}catch(_){}field.remove();toast(copied?'Instructions copied.':`Could not copy instructions: ${error.message}`);}
          });
          copyRow.append(copyButton);details.append(copyRow,instructions);
          header.append(icon,title,state);header.addEventListener('click',()=>{row.classList.toggle('expanded');header.setAttribute('aria-expanded',String(row.classList.contains('expanded')));});
          row.append(header,details);readiness.append(row);
        }
        document.getElementById('readinessProgress').style.width=`${Math.round(readyCount/requirements.length*100)}%`;
        document.getElementById('readinessSummary').textContent=readinessData.summary;
      }


      const adminConfigured = Boolean(data.admin?.configured);
      const changeAdminPasswordForm=document.getElementById('changeAdminPasswordForm');
      if(changeAdminPasswordForm)changeAdminPasswordForm.hidden=!adminConfigured;
      const profileAdminControls=document.getElementById('profileAdminControls');
      if(profileAdminControls)profileAdminControls.hidden=!adminConfigured;
      const profileList = document.getElementById('speakerProfilesList');
      const profileLanguages = Object.fromEntries(Object.entries(languages).map(([code, language]) => [code, language.name || code]));
      if (profileList.dataset.reactProfiles === 'true') {
        profileList.dispatchEvent(new CustomEvent('tara:speaker-profiles-state', {detail:{profiles,adminConfigured,languageNames:profileLanguages}}));
      }
      document.getElementById('profileAdminControls').classList.toggle('hidden', !adminConfigured);
      const completedProfiles = profiles.filter(person => person.enrolled);
      document.querySelector('.profile-action-buttons').classList.toggle('hidden', completedProfiles.length < 2);
      const target = document.getElementById('adminTargetProfileMount');
      const activeTarget = data.active_profile_id || data.primary_profile_id || '';
      const profileTargetState = {
        options:completedProfiles.map(person=>({id:person.id,label:`${person.name} · ${person.language_names.join(', ')}`})),
        selected:completedProfiles.some(person=>person.id===activeTarget)?activeTarget:''
      };
      target.dataset.profileState=JSON.stringify(profileTargetState);
      if(target.dataset.reactAdminTarget==='true')target.dispatchEvent(new CustomEvent('tara:admin-profile-state',{detail:profileTargetState}));
      else{
        const select=document.getElementById('adminTargetProfile');
        select.replaceChildren(...profileTargetState.options.map(option=>new Option(option.label,option.id)));
        select.value=profileTargetState.selected;
      }
      const voiceReady = model.runtime_available && model.numpy_available && model.model_available;
      const missing = [!model.runtime_available && 'sherpa-onnx', !model.numpy_available && 'NumPy', !model.model_available && 'a local speaker .onnx model'].filter(Boolean);
      setRecordingButtonAvailability(!voiceReady,!voiceReady,voiceReady?'Start a voice sample':'Enrollment is waiting for local prerequisites. Click to see setup steps.');
      const activeEnrollment = Boolean(activeSpeakerEnrollment);
      const profileMode=data.voice_input_mode!=='open';
      const voiceInputReady=!profileMode||voiceReady;
      micButton.disabled = !voiceInputReady || (profileMode&&!(completedProfiles.length||activeEnrollment));
      handsFreeButton.disabled = micButton.disabled;
      voiceEnrollmentActive = activeEnrollment;
      if (activeEnrollment) { micButton.disabled = false; handsFreeButton.disabled = false; }
      if(enrollmentFlowOpen&&!activeSpeakerEnrollment)updateEnrollmentLanguageState();
      if(profileMode&&!completedProfiles.length&&!activeEnrollment){
        const reason='Voice input needs an enrolled profile. An admin can choose “Continue without voice profiles” in Settings → Overview.';
        micButton.title=reason;handsFreeButton.title=reason;handsFreeButton.setAttribute('aria-label',reason);if(!handsFreeEnabled)updateVoiceHint(reason);
      } else if (profileMode&&!voiceReady && !activeEnrollment) {
        const reason = `Voice chat is locked until ${missing.join(', ')} are installed and configured in Settings. Text chat still works.`;
        micButton.title=reason; handsFreeButton.title=reason; handsFreeButton.setAttribute('aria-label',reason); if(!handsFreeEnabled) updateVoiceHint(reason);
      } else { micButton.title='Start voice typing'; if(!handsFreeEnabled){handsFreeButton.title=profileMode?'Start hands-free conversation':'Start hands-free conversation · speaker matching is off';handsFreeButton.setAttribute('aria-label',handsFreeButton.title);} }

      const approvals = document.getElementById('approvalList');
      if (approvals?.dataset.reactApprovals === 'true') {
        approvals.dispatchEvent(new CustomEvent('tara:approvals-state', {detail:data.approvals || []}));
      } else {
        approvals.replaceChildren();
        for (const approval of data.approvals || []) {
          const item=document.createElement('li');item.className='settings-item';const main=document.createElement('div');main.className='settings-item-main';
          const title=document.createElement('div');title.className='settings-item-title';title.textContent=approval.label;const desc=document.createElement('div');desc.className='settings-item-desc';desc.textContent=approval.enabled?'Enabled for this exact action.':'Disabled. Tara will ask again before doing this.';
          const toggle=document.createElement('input');toggle.type='checkbox';toggle.checked=approval.enabled;toggle.setAttribute('aria-label',`${approval.enabled?'Disable':'Enable'} approval: ${approval.label}`);
          toggle.addEventListener('change',async()=>{toggle.disabled=true;try{await postJSON('/api/settings/approval',{key:approval.key,enabled:toggle.checked});await loadSettings();}catch(error){toggle.checked=!toggle.checked;toast(error.message);}finally{toggle.disabled=false;}});
          main.append(title,desc);item.append(main,toggle);approvals.append(item);
        }
        if (!(data.approvals||[]).length) approvals.innerHTML='<li class="settings-empty">No saved approvals yet. Choose “Always allow this” in a confirmation to add one.</li>';
      }
      const skills=document.getElementById('skillsList');
      const skillState={skills:data.skills||[]};
      skills.dataset.skillsState=JSON.stringify(skillState);
      if(skills.dataset.reactSkills==='true')skills.dispatchEvent(new CustomEvent('tara:skills-state',{detail:skillState}));
      else{
        skills.replaceChildren();
        for(const skill of skillState.skills){const item=document.createElement('li');item.className='settings-item';const main=document.createElement('div');main.className='settings-item-main';const title=document.createElement('div');title.className='settings-item-title';title.textContent=skill.name;const desc=document.createElement('div');desc.className='settings-item-desc';desc.textContent=skill.description;main.append(title,desc);if(skill.source){const source=document.createElement('div');source.className='settings-item-source';source.textContent=`Source: ${skill.source}`;main.append(source);}const toggle=document.createElement('input');toggle.type='checkbox';toggle.checked=skill.enabled;toggle.setAttribute('aria-label',`${skill.enabled?'Disable':'Enable'} skill: ${skill.name}`);item.append(main,toggle);skills.append(item);}
      }
      const mcpList=document.getElementById('mcpServersList');
      const mcpState={servers:data.mcp_servers||[]};
      mcpList.dataset.mcpServersState=JSON.stringify(mcpState);
      if(mcpList.dataset.reactMcpServers==='true')mcpList.dispatchEvent(new CustomEvent('tara:mcp-servers-state',{detail:mcpState}));
      else{
      mcpList.replaceChildren();
      for(const server of mcpState.servers){
        const item=document.createElement('li');item.className='settings-item';
        const main=document.createElement('div');main.className='settings-item-main';
        const title=document.createElement('div');title.className='settings-item-title';title.textContent=server.name;
        const desc=document.createElement('div');desc.className='settings-item-desc';desc.textContent=`${server.status==='connected'?'Connected':'Unavailable'} · ${server.tool_count||0} tools${server.error?` · ${server.error}`:''}`;
        const toolNames=document.createElement('div');toolNames.className='settings-item-source';toolNames.textContent=(server.tools||[]).join(', ');
        main.append(title,desc,toolNames);
        const remove=document.createElement('button');remove.type='button';remove.className='memory-close';remove.textContent='Disconnect';
        remove.addEventListener('click',async()=>{remove.disabled=true;try{await postJSON('/api/settings/mcp/remove',{id:server.id});await loadSettings();toast(`Disconnected ${server.name}.`);}catch(error){toast(error.message);}finally{remove.disabled=false;}});
        item.append(main,remove);mcpList.append(item);
      }
      if(!mcpState.servers.length)mcpList.innerHTML='<li class="settings-empty">No MCP servers are connected.</li>';
      }
    }
    async function loadModelDiscovery() {
      const response=await fetch('/api/settings/model-discovery',{cache:'no-store'});
      const data=await response.json();
      if(!response.ok)throw new Error(data.error||'Could not load model discovery status.');
      renderModelDiscovery(data);
      return data;
    }
    function renderModelDiscovery(data) {
      modelDiscoverySnapshot=data;
      const checked=data.last_checked_at?new Date(data.last_checked_at).toLocaleString():'Not checked yet';
      const discoveryControls=document.getElementById('modelDiscoveryControls');
      const discoveryState={interval:Number(data.interval_days||30),status:`${data.running?'Checking model sources…':`Status: ${data.status||'not checked'}`} · Last check: ${checked}${data.enabled?'':' · Monthly checks paused'}`,enabled:Boolean(data.enabled)};
      discoveryControls.dataset.discoveryState=JSON.stringify(discoveryState);
      if(discoveryControls.dataset.reactModelDiscovery==='true')discoveryControls.dispatchEvent(new CustomEvent('tara:model-discovery-state',{detail:discoveryState}));
      const search=document.getElementById('modelCatalogSearch').value.trim().toLowerCase();
      const taskFilter=document.getElementById('modelCatalogTask').value;
      const sort=document.getElementById('modelCatalogSort').value;
      const list=document.getElementById('modelDiscoveryCandidates');
      const candidates=(data.report?.candidates||[]).filter(item=>(!taskFilter||item.task===taskFilter)&&(!search||`${item.id} ${item.task} ${item.license}`.toLowerCase().includes(search)));
      candidates.sort((a,b)=>sort==='recent'?String(b.last_modified||'').localeCompare(String(a.last_modified||'')):sort==='smallest'?(Math.min(...(a.gguf_variants||[]).map(v=>v.size_bytes||Number.MAX_SAFE_INTEGER))-Math.min(...(b.gguf_variants||[]).map(v=>v.size_bytes||Number.MAX_SAFE_INTEGER))):Number(b.downloads||0)-Number(a.downloads||0));
      const activeInstall=loadedSettings?.model_setup?.active_install;
      const candidateState={candidates,installed_models:data.installed_models||[],llama_cpp_models:data.llama_cpp_models||[],llama_cpp_installed:Boolean(data.llama_cpp_installed),specifications:data.specifications||{},ollama_installed:Boolean(data.ollama_installed),running:Boolean(data.running),operation_active:Boolean(activeInstall&&['queued','running','cancelling'].includes(activeInstall.status)),empty_message:data.report?'No models match these filters. Try another task or search term.':'No catalog results yet. Refresh to discover open models.',errors_message:data.report?.errors?.length?`Some task sources could not be checked: ${data.report.errors.map(error=>error.task).join(', ')}.`:'',notice:data.report?.notice||''};
      list.dataset.modelDiscoveryCandidatesState=JSON.stringify(candidateState);
      if(list.dataset.reactModelDiscoveryCandidates==='true')list.dispatchEvent(new CustomEvent('tara:model-discovery-candidates-state',{detail:candidateState}));
      else {
      list.replaceChildren();
      for(const candidate of candidates){
        const card=document.createElement('article');card.className='model-catalog-card';
        const header=document.createElement('header');const title=document.createElement('h4');title.textContent=candidate.id;
        const hasGguf=Boolean((candidate.gguf_variants||[]).length);const installSupported=candidate.task==='Text generation'||candidate.task==='Image-text-to-text';
        const variant=installSupported?((candidate.gguf_variants||[]).find(item=>item.quant==='Q4_K_M')||(candidate.gguf_variants||[])[0]):null;
        const modelName=variant?`${candidate.id.replace('/','--')}-${variant.quant.toLowerCase()}`:'';
        const llamaInstalled=(data.llama_cpp_models||[]).find(item=>item.id===modelName);const ollamaModelName=variant?`hf.co/${candidate.id}:${variant.quant}`:'';const installed=Boolean(llamaInstalled)||(data.installed_models||[]).includes(ollamaModelName);
        const specs=data.specifications||{};const neededMemory=variant?.minimum_memory_gb||Math.max(4,Math.floor((Number(variant?.size_bytes||candidate.estimated_storage_bytes||0)/1024**3)*1.25+3));
        const sizeGb=Number(variant?.download_gb||((Number(variant?.size_bytes||0)/1024**3).toFixed(1))||0);
        const providerReady=Boolean(data.llama_cpp_installed||data.ollama_installed);const fits=Boolean(variant&&providerReady&&Number(specs.memory_gb||0)>=neededMemory&&Number(specs.free_disk_gb||0)>=sizeGb+2);
        const badge=document.createElement('span');badge.className=`compatibility-pill ${installed?'':fits?'':'blocked'}`;badge.textContent=installed?'Installed':!variant?'Review model':!providerReady?'Install llama.cpp or Ollama':fits?'Fits this device':'May not fit';header.append(title,badge);card.append(header);
        const metrics=document.createElement('div');metrics.className='model-catalog-metrics';
        for(const value of [`${candidate.task}`,`${Number(candidate.downloads||0).toLocaleString()} downloads`,candidate.license||'License unknown',`Updated ${candidate.last_modified?new Date(candidate.last_modified).toLocaleDateString():'unknown'}`]){const pill=document.createElement('span');pill.textContent=value;metrics.append(pill);}card.append(metrics);
        const evalSummary=(candidate.evaluations||[]).slice(0,2).map(row=>`${row.dataset||row.task_type||'evaluation'} ${row.metric_name||row.metric_type||'score'} ${row.metric_value??''}`).join(' · ');
        const detail=document.createElement('p');detail.textContent=variant?`GGUF available · ${variant.quant} · about ${sizeGb} GB download · around ${neededMemory} GB memory minimum.${evalSummary?` Published evaluations: ${evalSummary}.`:''} Popularity is based on Hugging Face downloads.`:hasGguf?`GGUF files are available, but Tara does not yet have an installer for ${candidate.task.toLowerCase()}.${evalSummary?` Published evaluations: ${evalSummary}.`:''}`:`No compatible GGUF quant was found in this repository.${evalSummary?` Published evaluations: ${evalSummary}.`:''}`;card.append(detail);
        const actions=document.createElement('div');actions.className='model-catalog-actions';
        const link=document.createElement('a');link.href=candidate.url;link.rel='noopener noreferrer';link.target='_blank';link.textContent='Review model card and license';actions.append(link);
        if(variant){
          const select=document.createElement('select');select.className='catalog-variant';select.setAttribute('aria-label',`Quantization for ${candidate.id}`);
          for(const option of candidate.gguf_variants){const opt=document.createElement('option');opt.value=option.quant;const gb=option.size_bytes?(option.size_bytes/1024**3).toFixed(1):'?';opt.textContent=`${option.quant} · ${gb} GB`;select.append(opt);}
          if(candidate.gguf_variants.some(item=>item.quant==='Q4_K_M'))select.value='Q4_K_M';
          const operation=loadedSettings?.model_setup?.active_install;const operationActive=Boolean(operation&&['queued','running','cancelling'].includes(operation.status));
          const install=document.createElement('button');install.type='button';install.className='model-install-button';install.textContent=installed?'Installed':`Download & use · ${sizeGb} GB`;install.disabled=installed||!providerReady||Boolean(data.running)||operationActive||!fits;
          const providerSelect=document.createElement('select');providerSelect.className='catalog-variant';providerSelect.setAttribute('aria-label',`Provider for ${candidate.id}`);for(const [value,label] of [['llama.cpp','llama.cpp'],['ollama','Ollama']]){const option=document.createElement('option');option.value=value;option.textContent=label;option.disabled=value==='llama.cpp'&&!data.llama_cpp_installed||value==='ollama'&&!data.ollama_installed;providerSelect.append(option);}if(!data.llama_cpp_installed&&data.ollama_installed)providerSelect.value='ollama';actions.append(select,providerSelect);const visionInput=document.createElement('input');visionInput.type='checkbox';visionInput.disabled=!(candidate.vision_projectors||[]).some(file=>file.sha256);const visionLabel=document.createElement('label');visionLabel.append(visionInput,document.createTextNode(' Include verified vision projector'));if((candidate.vision_projectors||[]).length)actions.append(visionLabel);
          providerSelect.addEventListener('change',()=>{install.disabled=!(providerSelect.value==='llama.cpp'?data.llama_cpp_installed:data.ollama_installed)||Boolean(data.running)||operationActive;});select.addEventListener('change',()=>{const next=candidate.gguf_variants.find(item=>item.quant===select.value);const nextSize=Number(next?.size_bytes||0)/1024**3;const nextMemory=next?.minimum_memory_gb||Math.max(4,Math.floor(nextSize*1.25+3));install.textContent=`Download & use · ${nextSize.toFixed(1)} GB`;install.disabled=!(providerSelect.value==='llama.cpp'?data.llama_cpp_installed:data.ollama_installed)||Number(specs.memory_gb||0)<nextMemory||Number(specs.free_disk_gb||0)<nextSize+2||Boolean(data.running)||operationActive;});
          if(llamaInstalled){const remove=document.createElement('button');remove.type='button';remove.className='model-install-button';remove.textContent='Remove llama.cpp model';remove.addEventListener('click',async()=>{const yes=await confirmAction(`Remove ${candidate.id} (${variant.quant}) and delete its verified local GGUF files?`);if(!yes)return;remove.disabled=true;try{await postJSON('/api/models/uninstall',{model_id:`llama.cpp:${modelName}`});await loadSettings();toast('GGUF model removed.');}catch(error){toast(error.message);remove.disabled=false;}});actions.append(remove);}
          install.addEventListener('click',async()=>{const chosen=candidate.gguf_variants.find(item=>item.quant===select.value);const projector=visionInput.checked?candidate.vision_projectors?.find(file=>file.sha256):null;const gb=(Number(chosen?.size_bytes||0)+Number(projector?.size_bytes||0))/1024**3;const minRam=chosen?.minimum_memory_gb||Math.max(4,Math.floor(gb*1.25+3));const yes=await confirmAction(`Tara checked this device: ${specs.memory_gb} GB unified memory and ${specs.free_disk_gb} GB free. ${candidate.id} (${chosen.quant}) needs about ${gb.toFixed(1)} GB to download and around ${minRam} GB memory. Review the model card and license first. Download and select it for Tara chat?`);if(!yes)return;install.disabled=true;install.textContent='Starting download…';try{const result=await postJSON('/api/models/install',{model_id:'hf_gguf',provider:providerSelect.value,repo:candidate.id,quant:chosen.quant,vision:visionInput.checked,accepted_terms:true});await loadSettings();toast(providerSelect.value==='llama.cpp'?`${result.model_name} downloaded, checksum-verified, and registered.`:`${result.model_name} download started through Ollama.`);}catch(error){toast(error.message);install.disabled=false;install.textContent=`Download & use · ${gb.toFixed(1)} GB`;}});
          actions.append(install);
        }
        card.append(actions);list.append(card);
      }
      if(!candidates.length){const empty=document.createElement('div');empty.className='model-catalog-empty';empty.textContent=data.report?'No models match these filters. Try another task or search term.':'No catalog results yet. Refresh to discover open models.';list.append(empty);}
      if(data.report?.errors?.length){const item=document.createElement('div');item.className='model-catalog-empty';item.textContent=`Some task sources could not be checked: ${data.report.errors.map(error=>error.task).join(', ')}.`;list.append(item);}
      if(data.report?.notice){const item=document.createElement('p');item.className='catalog-footnote';item.textContent=data.report.notice;list.append(item);}
      }
      if(modelDiscoveryPoll){clearInterval(modelDiscoveryPoll);modelDiscoveryPoll=null;}
      if(data.running&&discoveryControls.dataset.reactModelDiscovery!=='true')modelDiscoveryPoll=setInterval(()=>loadModelDiscovery().catch(()=>{}),3000);
    }
    function renderModelCapabilities(catalog) {
      const reviewApprovalPercent=String(catalog.review_approval_percent??95);
      const reviewMaxIterations=String(catalog.review_max_iterations??3);
      const reviewSettingsMount=document.getElementById('modelReviewThreshold');
      if(reviewSettingsMount.dataset.reactReviewThreshold==='true'){
        reviewSettingsMount.dispatchEvent(new CustomEvent('tara:review-settings-state',{detail:{approvalPercent:reviewApprovalPercent,maxIterations:reviewMaxIterations}}));
      }else{
        document.getElementById('videoReviewApprovalPercent').value=reviewApprovalPercent;
        document.getElementById('videoReviewMaxIterations').value=reviewMaxIterations;
      }
      const list=document.getElementById('modelCapabilityList');
      const capabilityState={capabilities:catalog.capabilities||[]};
      list.dataset.modelCapabilityState=JSON.stringify(capabilityState);
      if(list.dataset.reactModelCapabilities==='true')list.dispatchEvent(new CustomEvent('tara:model-capability-state',{detail:capabilityState}));
      else {
      list.replaceChildren();
      for(const capability of capabilityState.capabilities) {
        const row=document.createElement('div');row.className='model-capability-row';
        const label=document.createElement('div');const title=document.createElement('strong');title.textContent=capability.name;
        const description=document.createElement('small');description.textContent=capability.description;label.append(title,description);
        const control=document.createElement('div');const select=document.createElement('select');select.setAttribute('aria-label',`Model for ${capability.name}`);
        const choices=capability.compatible_models||[];
        if(!choices.length){const option=new Option('No compatible model installed','');option.disabled=true;select.append(option);select.disabled=true;}
        else {
          select.append(new Option('Select a model',''));
          for(const model of choices)select.append(new Option(`${model.name} · ${model.provider}`,model.id));
          select.value=capability.selected||'';
          select.addEventListener('change',async()=>{
            const selected=select.value;const prior=capability.selected||'';
            if(selected&&selected!==prior&&!await confirmAction(`Enable ${choices.find(item=>item.id===selected)?.name||'this model'} for ${capability.name}? Tara will use it for future requests that need this capability.`)){select.value=prior;return;}
            select.disabled=true;setModelCapabilityFeedback(`Saving ${capability.name} model…`);
            try{await postJSON('/api/settings/model-capabilities',{assignments:{[capability.id]:select.value}});await loadSettings();setModelCapabilityFeedback(`${capability.name} model saved.`);}
            catch(error){setModelCapabilityFeedback(`Model assignment was not saved. ${error.message}`);select.disabled=false;}
          });
        }
        const hint=document.createElement('div');hint.className='model-capability-hint';hint.textContent=capability.status==='available'?`Selected: ${capability.installed_model||'Choose a model'}`:capability.hint;
        control.append(select,hint);row.append(label,control);list.append(row);
      }
      }
      const inventory=document.getElementById('aiModelInventory');
      const inventoryState={models:catalog.models||[]};
      inventory.dataset.modelInventoryState=JSON.stringify(inventoryState);
      if(inventory.dataset.reactModelInventory==='true')inventory.dispatchEvent(new CustomEvent('tara:model-inventory-state',{detail:inventoryState}));
      else{
      inventory.replaceChildren();
      for(const model of inventoryState.models) {
        const item=document.createElement('li');item.className='model-inventory-item';
        const name=document.createElement('strong');name.textContent=`${model.name} · ${model.provider}`;
        const status=document.createElement('span');status.textContent=model.installed?'Installed and compatible':model.hint||'Not installed';
        item.append(name,status);inventory.append(item);
      }
      if(!inventoryState.models.length)inventory.innerHTML='<li class="settings-empty">No model providers were detected.</li>';
      }
    }
    function aiModelsTabIsActive(){
      return modelUsageTabSelected;
    }
    function updateInstalledChatModelState(textModel, capabilityCatalog={}, operationActive=false){
      const installedList=document.getElementById('installedChatModels');
      if(!installedList)return;
      const assignments=capabilityCatalog.capabilities||[];
      const runningModels=textModel.running_models;
      const models=(textModel.installed_models||[]).map(name=>{
        const current=name===textModel.selected;
        const assigned=assignments.some(cap=>cap.selected===`ollama:${name}`);
        const inUse=Array.isArray(runningModels)&&runningModels.includes(name);
        const usageUnknown=runningModels===null||runningModels===undefined;
        const status=inUse?'Currently loaded by Ollama':current?'Selected for Tara chat':assigned?'Assigned to an AI capability':'Installed in Ollama';
        const title=inUse?'Wait until Ollama unloads this model before removing it':assigned?'Select another model for the assigned Tara capability before removing it':usageUnknown?'Tara cannot verify whether Ollama is using this model':'Delete this model from Ollama';
        return {name,status,disabled:assigned||inUse||usageUnknown||operationActive,title};
      });
      const state={models};
      installedList.dataset.installedModelState=JSON.stringify(state);
      if(installedList.dataset.reactInstalledModels==='true'){
        installedList.dispatchEvent(new CustomEvent('tara:installed-model-state',{detail:state}));
        return;
      }
      installedList.replaceChildren();
      for(const model of models){
        const item=document.createElement('div');item.className='installed-chat-model';
        const copy=document.createElement('div');const label=document.createElement('strong');label.textContent=model.name;
        const sub=document.createElement('small');sub.textContent=model.status;copy.append(label,sub);
        const remove=document.createElement('button');remove.type='button';remove.className='memory-close';remove.textContent='Remove';remove.disabled=model.disabled;remove.title=model.title;
        remove.addEventListener('click',async()=>{const yes=await confirmAction(`Remove ${model.name} and delete its local model files from Ollama? This cannot be undone.`);if(!yes)return;remove.disabled=true;try{const result=await postJSON('/api/models/uninstall',{model_name:model.name});await loadSettings();toast(`${result.model_name} removal started.`);}catch(error){toast(error.message);remove.disabled=false;}});
        item.append(copy,remove);installedList.append(item);
      }
      if(!models.length){const empty=document.createElement('p');empty.className='catalog-footnote';empty.textContent='No local chat models found in Ollama yet.';installedList.append(empty);}
    }
    function stopModelUsageCheck(){
      modelUsageCheckGeneration++;
      if(modelUsagePoll){clearTimeout(modelUsagePoll);modelUsagePoll=null;}
      modelUsageRequestAbort?.abort();modelUsageRequestAbort=null;
    }
    function startModelUsageCheck(){
      if(modelUsageTabSelected&&verifiedModelUsage)return;
      stopModelUsageCheck();
      modelUsageTabSelected=true;
      verifiedModelUsage=null;
      const generation=modelUsageCheckGeneration;
      const cached=loadedSettings?.model_setup||{};
      const cachedTextModel=cached.text_model||{};
      updateInstalledChatModelState({...cachedTextModel,running_models:null},loadedSettings?.ai_model_capabilities||{},Boolean(cached.active_install&&['queued','running','cancelling'].includes(cached.active_install.status)));
      const check=async()=>{
        if(generation!==modelUsageCheckGeneration||!aiModelsTabIsActive())return;
        const controller=new AbortController();modelUsageRequestAbort=controller;
        try{
          const response=await fetch('/api/models/setup?check_usage=1',{cache:'no-store',signal:controller.signal});
          const latest=await response.json();
          if(!response.ok)throw new Error(latest.error||'Could not check Ollama model usage.');
          if(generation!==modelUsageCheckGeneration||!aiModelsTabIsActive())return;
          const textModel=latest.text_model||{};
          if(Array.isArray(textModel.running_models)){
            verifiedModelUsage=textModel;
            if(modelUsagePoll){clearTimeout(modelUsagePoll);modelUsagePoll=null;}
          }
          updateInstalledChatModelState(textModel,loadedSettings?.ai_model_capabilities||{},Boolean(latest.active_install&&['queued','running','cancelling'].includes(latest.active_install.status)));
        }catch(error){
          if(error?.name!=='AbortError'&&generation===modelUsageCheckGeneration&&aiModelsTabIsActive()){
            updateInstalledChatModelState({...cachedTextModel,running_models:null},loadedSettings?.ai_model_capabilities||{},Boolean(cached.active_install&&['queued','running','cancelling'].includes(cached.active_install.status)));
          }
        }finally{
          if(modelUsageRequestAbort===controller)modelUsageRequestAbort=null;
          if(generation===modelUsageCheckGeneration&&aiModelsTabIsActive()&&!verifiedModelUsage&&!modelUsagePoll){
            modelUsagePoll=setTimeout(()=>{modelUsagePoll=null;void check();},3000);
          }
        }
      };
      void check();
    }
    function renderModelSetup(setup, capabilityCatalog={}) {
      const specs=setup.specifications||{};let textModel=setup.text_model||{};
      if(aiModelsTabIsActive()&&verifiedModelUsage)textModel={...textModel,...verifiedModelUsage};
      const firstRun=document.getElementById('firstRunSetup');
      const firstRunState={visible:!Boolean(textModel.available),title:textModel.runner_installed?'Add Tara’s first chat model':'Connect a local model runner',text:textModel.runner_installed?'Choose and install a local text model before starting a chat.':'Install Ollama to run text models locally, then choose a model here.'};
      if(firstRun.dataset.reactFirstRunSetup==='true'){
        firstRun.dataset.firstRunState=JSON.stringify(firstRunState);
        firstRun.dispatchEvent(new CustomEvent('tara:first-run-setup-state',{detail:firstRunState}));
      }else{
        firstRun.hidden=!firstRunState.visible;
        document.getElementById('firstRunTitle').textContent=firstRunState.title;
        document.getElementById('firstRunText').textContent=firstRunState.text;
      }
      setModelSetupMachineStatus(`This machine: ${specs.processor_name||specs.architecture||'hardware unknown'} · macOS ${specs.os_version||'unknown'} · ${specs.memory_gb??'—'} GB unified memory · ${specs.free_disk_gb??'—'} GB free · FFmpeg ${specs.ffmpeg_available?'available':'missing'} · Ollama ${textModel.runner_installed?'installed':'not detected'}.`);
      const grid=document.getElementById('modelSetupGrid');
      const active=setup.active_install;
      const operationActive=Boolean(active&&['queued','running','cancelling'].includes(active.status));
      if(aiModelsTabIsActive())updateInstalledChatModelState(textModel,capabilityCatalog,operationActive);
      const recommendedState={specifications:specs,text_model:{runner_installed:Boolean(textModel.runner_installed),installed_models:textModel.installed_models||[],selected:textModel.selected||'',suggested:textModel.suggested||[]},operation_active:operationActive};
      grid.dataset.recommendedModelState=JSON.stringify(recommendedState);
      if(grid.dataset.reactRecommendedModels==='true')grid.dispatchEvent(new CustomEvent('tara:recommended-model-state',{detail:recommendedState}));
      else {
      grid.replaceChildren();
      const progress=document.getElementById('modelSetupProgress');
      const progressState=active?{job_id:active.job_id,model_name:active.model_name,kind:active.kind,status:active.status,phase:active.phase,progress:active.progress,progress_percent:Math.max(0,Math.min(100,Number(active.progress_percent||0))),resumable:Boolean(active.resumable)}:null;
      progress.dataset.setupProgressState=JSON.stringify({active:progressState});
      if(progress.dataset.reactModelSetupProgress==='true')progress.dispatchEvent(new CustomEvent('tara:model-setup-progress-state',{detail:{active:progressState}}));
      else {
      let progressText=null;
      if(active){
        const phases=[['preflight','Check device'],['download','Download'],['verify','Verify'],['configure','Configure'],['ready','Ready']];
        const percent=Math.max(0,Math.min(100,Number(active.progress_percent||0)));
        const currentIndex=Math.max(0,phases.findIndex(item=>item[0]===active.phase));
        progressText=document.createElement('span');progressText.textContent=`${active.model_name}: ${active.progress} · ${percent}%`;
        const heading=document.createElement('strong');heading.textContent=active.kind==='ollama_uninstall'?`Removing ${active.model_name}`:`Preparing ${active.model_name}`;
        const pct=document.createElement('span');pct.className='model-progress-percent';pct.textContent=`${percent}%`;
        const bar=document.createElement('progress');bar.max=100;bar.value=percent;bar.setAttribute('aria-label',`${active.model_name} setup progress`);
        const pipeline=document.createElement('ol');pipeline.className='model-setup-pipeline';
        phases.forEach(([id,label],index)=>{const step=document.createElement('li');step.textContent=label;step.className=percent===100||index<currentIndex?'is-done':index===currentIndex?'is-current':'';pipeline.append(step);});
        const note=document.createElement('p');note.textContent=active.status==='complete'?(active.kind==='ollama_uninstall'?'Model removed.':'Model is configured and ready now; no Tara or system restart is needed.'):active.status==='interrupted'?(active.kind==='ollama_uninstall'?'Tara restarted during removal. Check the installed model list before trying removal again.':'The transfer was checkpointed. Resume continues using Ollama’s retained partial files.') :active.progress;
        progress.replaceChildren(heading,pct,bar,pipeline,note);progress.hidden=false;
        if(['queued','running'].includes(active.status)&&active.kind!=='ollama_uninstall'){const cancel=document.createElement('button');cancel.type='button';cancel.className='memory-close';cancel.textContent='Cancel download';cancel.addEventListener('click',async()=>{cancel.disabled=true;try{await postJSON(`/api/models/install/${encodeURIComponent(active.job_id)}/cancel`,{});progressText.textContent='Cancellation requested…';}catch(error){cancel.disabled=false;toast(error.message);}});progress.append(cancel);}
        if(active.resumable&&['interrupted','failed','cancelled'].includes(active.status)){const resume=document.createElement('button');resume.type='button';resume.className='memory-close';resume.textContent='Resume download';resume.addEventListener('click',async()=>{resume.disabled=true;resume.textContent='Resuming…';try{await postJSON(`/api/models/install/${encodeURIComponent(active.job_id)}/resume`,{});await loadSettings();toast('Resuming from the retained partial download.');}catch(error){toast(error.message);resume.disabled=false;resume.textContent='Resume download';}});progress.append(resume);}
      } else {progress.replaceChildren();progress.hidden=true;}
      }
      if(modelSetupPoll){clearInterval(modelSetupPoll);modelSetupPoll=null;}
      if((active?.status==='queued'||active?.status==='running')&&progress.dataset.reactModelSetupProgress!=='true') modelSetupPoll=setInterval(async()=>{
        try { const response=await fetch(`/api/models/install/${encodeURIComponent(active.job_id)}`,{cache:'no-store'});const job=await response.json();if(!response.ok)throw new Error(job.error||'Could not check download progress.');
          const nextProgress={job_id:job.job_id,model_name:job.model_name,kind:job.kind,status:job.status,phase:job.phase,progress:job.progress,progress_percent:Math.max(0,Math.min(100,Number(job.progress_percent||0))),resumable:Boolean(job.resumable)};
          if(progress.dataset.reactModelSetupProgress==='true')progress.dispatchEvent(new CustomEvent('tara:model-setup-progress-state',{detail:{active:nextProgress}}));
          else progressText.textContent=`${job.model_name}: ${job.progress} · ${job.progress_percent||0}%`;
          if(!['queued','running'].includes(job.status)){clearInterval(modelSetupPoll);modelSetupPoll=null;await loadSettings();if(job.status==='complete')toast(job.kind==='ollama_uninstall'?`${job.model_name} removed.`:`${job.model_name} is ready to use in Tara now.`);else if(job.status==='failed')toast(`${job.model_name} operation could not be completed. ${job.progress}`);}
        } catch(error){
          if(progress.dataset.reactModelSetupProgress==='true')progress.dispatchEvent(new CustomEvent('tara:model-setup-progress-result',{detail:{error:`Download status unavailable. ${error.message}`}}));
          else if(progressText)progressText.textContent=`Download status unavailable. ${error.message}`;
        }
      },2500);
      for(const textChoice of textModel.suggested||[]) {
        const card=document.createElement('article');card.className='model-setup-card';
        const header=document.createElement('header');const title=document.createElement('h4');title.textContent=`${textChoice.display_name||textChoice.name} · local chat`;
        const installed=(textModel.installed_models||[]).includes(textChoice.name);const ready=installed&&textModel.selected===textChoice.name;
        const compatible=Boolean(textModel.runner_installed)&&Number(specs.memory_gb||0)>=textChoice.memory_gb&&Number(specs.free_disk_gb||0)>=textChoice.size_gb+2;
        const hasMemory=Number(specs.memory_gb||0)>=Number(textChoice.memory_gb||0);const hasDisk=Number(specs.free_disk_gb||0)>=Number(textChoice.size_gb||0)+2;
        const badge=document.createElement('span');badge.className=`compatibility-pill ${compatible?'':'blocked'}`;badge.textContent=ready?'Ready for chat':!textModel.runner_installed?'Ollama required':!hasMemory?`Needs ${textChoice.memory_gb} GB · has ${specs.memory_gb} GB`:!hasDisk?`Needs ${Number(textChoice.size_gb)+2} GB free disk`:textChoice.warning?'Tight memory fit':textChoice.recommended?'Recommended':'Compatible';header.append(title,badge);
        const description=document.createElement('p');description.textContent=ready?'Selected local language model.':installed?'Installed and ready to select for chat.':textChoice.description||(textModel.runner_installed?'Local model for chat and compatible Tara tasks.':'Install the Ollama model runner, then return here to add this model.');
        const cells=[['Memory',`${textChoice.memory_gb} GB`],['Download',`~${textChoice.size_gb} GB`],['Runtime',textChoice.provider||'Ollama'],['License',textChoice.license||'Review license'],...(textChoice.recommended_context_window?[['Tara context cap',`${Number(textChoice.recommended_context_window).toLocaleString()} tokens`]]:[])];
        const details=document.createElement('div');details.className='model-setup-specs';for(const [label,value] of cells){const cell=document.createElement('div');const small=document.createElement('small');small.textContent=label;const strong=document.createElement('strong');strong.textContent=value;cell.append(small,strong);details.append(cell);}
        card.append(header,description,details);
        if(textChoice.warning){const warning=document.createElement('p');warning.className='model-setup-warning';warning.textContent=textChoice.warning;card.append(warning);}
        const source=document.createElement('p');source.textContent='Model source: ';
        const link=document.createElement('a');link.href=textChoice.source_url||textChoice.license_url||'https://ollama.com/library';link.textContent='Open model card or library';link.rel='noreferrer';source.append(link);card.append(source);
        let action=null;
        if(installed){action=document.createElement('button');action.type='button';action.className=`model-install-button${ready?' is-selected':''}`;action.textContent=ready?'Selected for chat':'Use this model';action.disabled=ready;action.addEventListener('click',async()=>{action.disabled=true;action.textContent='Selecting…';try{await postJSON('/api/settings/model-capabilities',{assignments:{text_generation:`ollama:${textChoice.name}`}});await loadSettings();toast(`${textChoice.name} selected for chat.`);}catch(error){toast(error.message);action.textContent='Use this model';action.disabled=false;}});}
        else {action=document.createElement('button');action.type='button';action.className='model-install-button';action.textContent=`Download ${textChoice.size_gb} GB`;action.disabled=!compatible||operationActive;action.addEventListener('click',async()=>{const yes=await confirmAction(`Tara detected ${specs.memory_gb} GB unified memory and ${specs.free_disk_gb} GB free. ${textChoice.display_name||textChoice.name} needs about ${textChoice.size_gb} GB of disk and ${textChoice.memory_gb} GB of runtime memory.${textChoice.warning?`\n\nMemory warning: ${textChoice.warning}`:''}\n\nDownload and configure it for Tara chat?`);if(!yes)return;action.disabled=true;try{await postJSON('/api/models/install',{model_id:`ollama:${textChoice.id}`,accepted_terms:true});await loadSettings();}catch(error){toast(error.message);action.disabled=false;}});}
        card.append(action);
        if(!textModel.runner_installed){const help=document.createElement('p');help.textContent='Ollama is not installed. Download the official app from ollama.com, install it, then reopen Tara.';const ollamaLink=document.createElement('a');ollamaLink.href='https://ollama.com/download/mac';ollamaLink.textContent='Get Ollama for macOS';ollamaLink.rel='noreferrer';card.append(help,ollamaLink);}
        grid.append(card);
      }
      }
      for(const model of setup.models||[]) {
        const card=document.createElement('article');card.className='model-setup-card';
        const header=document.createElement('header');const title=document.createElement('h4');title.textContent=model.name;
        const badge=document.createElement('span');badge.className=`compatibility-pill ${model.compatible?(model.limited?'limited':''):'blocked'}`;
        badge.textContent=model.selected?'Selected':!model.compatible?'Not compatible':model.limited?'Compatible · low memory':'Compatible';header.append(title,badge);
        const description=document.createElement('p');
        description.textContent=model.selected?'Selected for video generation, upscaling, and section updates.':model.ready?'Installed and ready to use.':model.installed?model.message:`${model.message} Adapter: ${model.runtime}.`;
        const values=[['Minimum memory',`${model.min_memory_gb} GB`],['Recommended',`${model.recommended_memory_gb} GB`],['Download',`~${model.size_gb} GB`],['Install location',model.default_path]];
        const specGrid=document.createElement('div');specGrid.className='model-setup-specs';
        for(const [label,value] of values){const cell=document.createElement('div');const small=document.createElement('small');small.textContent=label;const strong=document.createElement('strong');strong.textContent=value;cell.append(small,strong);specGrid.append(cell);}
        card.append(header,description,specGrid);
        if(model.issues?.length){const issue=document.createElement('p');issue.textContent=model.issues.join(' ');card.append(issue);}
        const license=document.createElement('p');license.textContent=`License (${model.license||'review terms'}): `;
        const licenseLink=document.createElement('a');licenseLink.href=model.license_url;licenseLink.textContent='Review license terms';licenseLink.rel='noreferrer';
        license.append(licenseLink);card.append(license);
        let bucketInput=null;
        if(model.source_url){const source=document.createElement('p');source.textContent='Model source: ';const sourceLink=document.createElement('a');sourceLink.href=model.source_url;sourceLink.textContent=model.installer==='huggingface_bucket_sync'?model.bucket_id:'Hugging Face model repository';sourceLink.rel='noreferrer';source.append(sourceLink);card.append(source);
          if(model.installer==='huggingface_bucket_sync'&&!model.installed){const sourceLabel=document.createElement('label');sourceLabel.className='model-bucket-source';sourceLabel.textContent='Hugging Face bucket ID';bucketInput=document.createElement('input');bucketInput.type='text';bucketInput.value=model.bucket_id||'';bucketInput.autocomplete='off';bucketInput.spellcheck=false;bucketInput.addEventListener('input',()=>{const value=bucketInput.value.trim();sourceLink.href=`https://huggingface.co/buckets/${value}`;sourceLink.textContent=value||'Enter bucket namespace/name';});sourceLabel.append(bucketInput);card.append(sourceLabel);}
        }
        if(model.id==='ltx25_mlx_q8'&&!setup.huggingface_auth_configured&&!model.installed){const auth=document.createElement('p');auth.textContent='Authenticate Tara’s Hugging Face CLI with `hf auth login`. The saved account needs read access to the configured model bucket.';card.append(auth);}
        if(['ltx23_mlx_q4','ltx25_mlx_q8'].includes(model.id)&&!model.license_acknowledged){const label=document.createElement('label');const check=document.createElement('input');check.type='checkbox';check.dataset.licenseConsent=model.id;const consent=model.id==='ltx25_mlx_q8'?' I reviewed and accept the LTX-2.x Community License.':' I reviewed and accept the LTX-2 Community License and Gemma Terms of Use.';label.append(check,document.createTextNode(consent));card.append(label);}
        let action=null;
        if(model.ready){action=document.createElement('button');action.type='button';action.className=`model-install-button${model.selected?' is-selected':''}`;action.textContent=model.selected?'Selected for video':'Use this model';action.disabled=Boolean(model.selected);action.addEventListener('click',async()=>{
          if(!await confirmAction(`Enable ${model.name} for video generation, upscaling, and section updates?`))return;
          action.disabled=true;action.textContent='Enabling…';try{await postJSON('/api/settings/model-capabilities',{assignments:{video_generation:model.id,video_upscaling:model.id,video_section_update:model.id}});await loadSettings();toast(`${model.name} enabled for video. Try your request again.`);}catch(error){toast(error.message);action.textContent='Use this model';action.disabled=false;}
        });}
        else if(model.installed&&!model.license_acknowledged&&model.id==='ltx25_mlx_q8'){action=document.createElement('button');action.type='button';action.className='model-install-button';action.textContent='Accept terms and enable';action.addEventListener('click',async()=>{
          const check=card.querySelector('[data-license-consent="ltx25"]');if(!check?.checked){toast('Review the linked license and check the agreement first.');return;}action.disabled=true;try{await postJSON('/api/models/license/ltx25',{accepted:true});await loadSettings();toast('LTX-2.5 is enabled. Select it to use for video generation.');}catch(error){toast(error.message);}finally{action.disabled=false;}
        });}
        else if(!model.installed){action=document.createElement('button');action.type='button';action.className='model-install-button';action.textContent=`Download ${model.size_gb} GB`;action.disabled=!model.compatible||operationActive||!setup.huggingface_auth_configured;action.addEventListener('click',async()=>{
          const terms=card.querySelector(`[data-license-consent="${model.id}"]`);
          if(['ltx23_mlx_q4','ltx25_mlx_q8'].includes(model.id)&&!model.license_acknowledged&&!terms?.checked){toast('Review the linked license and confirm before downloading.');return;}
          const confirmed=await confirmAction(`Tara checked this machine: ${specs.architecture}, ${specs.memory_gb} GB memory, ${specs.free_disk_gb} GB free. ${model.name} needs about ${model.size_gb} GB to download and at least ${model.min_memory_gb} GB memory${model.limited?' (low-memory mode; below recommended memory)':''}. Continue?`);
          if(!confirmed)return;action.disabled=true;
          try{await postJSON('/api/models/install',{model_id:model.id,accepted_terms:true,...(bucketInput?{bucket_id:bucketInput.value.trim()}:{})});await loadSettings();}
          catch(error){toast(error.message);action.disabled=false;}
        });}
        if(action)card.append(action);
        grid.append(card);
      }
    }
    const recommendedGrid=document.getElementById('modelSetupGrid');
    const discoveryControls=document.getElementById('modelDiscoveryControls');
    function selectSettingsTab(name) {
      const tablist = document.querySelector('.settings-tabs');
      tablist?.dispatchEvent(new CustomEvent('tara:settings-tab-state', {detail:{tab:name}}));
    }
    document.querySelector('.settings-tabs')?.addEventListener('tara:settings-tab-state',event=>{
      const tab=event.detail?.tab;
      if(tab==='models'){
        if(!modelUsageTabSelected)startModelUsageCheck();
      }else{
        modelUsageTabSelected=false;verifiedModelUsage=null;stopModelUsageCheck();
      }
    });
    const stopModelUsageForWorkspaceChange=()=>{modelUsageTabSelected=false;verifiedModelUsage=null;stopModelUsageCheck();};
    listen(document, 'tara:workspace-show-chat',stopModelUsageForWorkspaceChange);
    listen(document, 'tara:open-video-studio',stopModelUsageForWorkspaceChange);
    listen(document, 'tara:settings-toggle-request', () => {
      if(!document.getElementById('settingsDialog').classList.contains('hidden')){showChatWorkspace();return;}
      openSettingsSection('overview');
    });
    async function openSettingsSection(tab) {
      selectSettingsTab(tab);
      document.dispatchEvent(new CustomEvent('tara:workspace-show-settings'));
      document.querySelector('#settingsDialog .settings-body')?.scrollTo({top:0});
      setWorkspaceSubtitle(tab === 'models' ? 'Browse local AI models and capabilities' : ['skills','tools'].includes(tab) ? 'Manage Tara’s skills and connected tools' : 'Adjust Tara’s local settings');
      setMainNav('');
      try { await loadSettings(); } catch(error) { toast(error.message); }
    }
    function setMainNav(active) {
      if(document.getElementById('workspaceTitle')?.dataset.reactWorkspaceTitle==='true')document.dispatchEvent(new CustomEvent('tara:main-navigation-state',{detail:{active}}));
      else document.querySelectorAll('.utility-destination[data-main-nav="true"]').forEach(button=>{if(button.id===active)button.setAttribute('aria-current','page');else button.removeAttribute('aria-current');});
    }
    function usedVideoProjectTitles(excludeId='') {
      return new Set([
        ...conversationItems.filter(item=>item.kind==='video'&&item.id!==excludeId).map(item=>String(item.title||'').trim()),
      ].map(title=>title.toLocaleLowerCase()));
    }
    function uniqueVideoProjectTitle(candidate,excludeId='') {
      const used=usedVideoProjectTitles(excludeId);const base=String(candidate||'').trim().slice(0,80)||'Video Project';
      if(!used.has(base.toLocaleLowerCase()))return base;
      let number=1;while(used.has(`${base} (${number})`.toLocaleLowerCase()))number++;
      return `${base} (${number})`.slice(0,80);
    }
    function projectTitleFromInput(excludeId='') {
      const requested=document.getElementById('videoTitle').value.trim();
      const prompt=document.getElementById('videoPrompt').value.trim();
      let title=requested;
      if(!title&&prompt){
        title=prompt.split(/\n|(?<=[.!?])\s+/)[0].trim().replace(/^(?:create|make|generate)\s+(?:a\s+)?(?:video|film|clip)\s+(?:about|of|showing)\s+/i,'');
        title=title.replace(/[.!?]+$/,'').slice(0,72).trim();
      }
      if(title)return uniqueVideoProjectTitle(title,excludeId);
      const used=usedVideoProjectTitles(excludeId);let number=1;
      while(used.has(`video project (${number})`))number++;
      return `Video Project (${number})`;
    }
    function setVideoProjectTitle(value) {
      document.getElementById('videoProjectNameControl')?.dispatchEvent(new CustomEvent('tara:video-project-title-state',{detail:{value}}));
    }
    async function ensureVideoConversation() {
      const form=document.getElementById('videoProjectForm');
      const currentId=form.dataset.conversationId||'';
      const title=projectTitleFromInput(currentId);
      setVideoProjectTitle(title);
      if(currentId&&!currentId.startsWith('local-')){
        const existing=conversationItems.find(item=>item.id===currentId);
        if(existing&&existing.title!==title){
          const result=await postJSON('/api/conversations/rename',{id:currentId,title});
          existing.title=result.conversation.title;setVideoProjectTitle(existing.title);renderConversationList();
        }
        return currentId;
      }
      const data=await postJSON('/api/conversations',{kind:'video',title});
      const conversation=data.conversation;
      setVideoProjectTitle(conversation.title);
      form.dataset.conversationId=conversation.id;form.dataset.localDraft='false';
      activeConversationId=conversation.id;conversationItems.unshift(conversation);renderConversationList();
      return conversation.id;
    }
    listen(document, 'tara:open-video-studio',event=>{
      const detail=event.detail||{};
      setSidebarMode('video');
      setMainNav('navVideo');
      if(detail.view==='category-videos'&&detail.newProject){
        activeConversationId='';
        clearChatMessages();
        renderConversationList();
      }
    });
    listen(document, 'tara:first-run-open-tools',()=>openSettingsSection('skills'));
    listen(document, 'tara:first-run-open-models',()=>openSettingsSection('models'));
    let enrollmentCapture = false;
    listen(document, 'tara:voice-preview-availability-request',event=>{
      const availability=event.detail?.availability;
      if(availability)availability.blocked=Boolean(recorder||enrollmentCapture);
    });
    const enrollmentSelectorsMount=document.getElementById('enrollmentSelectorsMount');
    const enrollmentPrompt=document.getElementById('enrollmentPrompt');
    const startRecordingButton=document.getElementById('startRecordingButton');
    const startRecordingButtonLabelMount=document.getElementById('startRecordingButtonLabelMount');
    function getRecordingButtonState(){
      try{return JSON.parse(startRecordingButtonLabelMount.dataset.uiState||'{}');}
      catch{return {label:'Start Recording',disabled:false,blocked:false,ariaDisabled:false,title:'',hidden:false,starting:false,recording:false};}
    }
    function setRecordingButtonState(patch){
      const state={...getRecordingButtonState(),...patch};
      startRecordingButtonLabelMount.dataset.uiState=JSON.stringify(state);
      startRecordingButtonLabelMount.dispatchEvent(new CustomEvent('tara:speaker-recording-state',{detail:state}));
    }
    function setRecordingButtonLabel(label){setRecordingButtonState({label});}
    function setRecordingButtonAvailability(blocked,ariaDisabled,title=''){
      setRecordingButtonState({blocked:Boolean(blocked),ariaDisabled:Boolean(ariaDisabled),title});
    }
    function recordingButtonLabel(){return getRecordingButtonState().label||'Start Recording';}
    function getEnrollmentSelectorState(){
      try{return JSON.parse(enrollmentSelectorsMount.dataset.state||'{}');}
      catch{return {profiles:[],languages:[],profileId:'',language:'en',profileDisabled:false,languageDisabled:false};}
    }
    function updateEnrollmentSelectorState(patch){
      const state={...getEnrollmentSelectorState(),...patch};
      enrollmentSelectorsMount.dataset.state=JSON.stringify(state);
      enrollmentSelectorsMount.dispatchEvent(new CustomEvent('tara:enrollment-selectors-state',{detail:state}));
      return state;
    }
    function enrollmentProfileId(){return getEnrollmentSelectorState().profileId||'';}
    function enrollmentLanguageCode(){return getEnrollmentSelectorState().language||'en';}
    function setEnrollmentSelectorsDisabled(disabled){updateEnrollmentSelectorState({profileDisabled:disabled,languageDisabled:disabled});}
    enrollmentSelectorsMount.addEventListener('tara:enrollment-profile-request',event=>{
      const profileId=event.detail?.value||'';
      updateEnrollmentSelectorState({profileId});
      selectNextEnrollmentLanguage(profileId,'');
    });
    enrollmentSelectorsMount.addEventListener('tara:enrollment-language-request',event=>{
      updateEnrollmentSelectorState({language:event.detail?.value||'en'});
      refreshEnrollmentParagraph();updateEnrollmentLanguageState();
    });
    function refreshEnrollmentParagraph(){
      const info=loadedSettings?.languages?.[enrollmentLanguageCode()]||loadedSettings?.languages?.en;
      if(info){
        const state={text:info.paragraph,lang:info.locale,dir:enrollmentLanguageCode()==='ur'?'rtl':'auto'};
        enrollmentPrompt.dataset.promptText=state.text;enrollmentPrompt.dataset.promptLang=state.lang;enrollmentPrompt.dataset.promptDir=state.dir;
        enrollmentPrompt.dispatchEvent(new CustomEvent('tara:enrollment-prompt-state',{detail:state}));
      }
    }
    function setEnrollmentHint(text){
      const hint=document.getElementById('enrollHint');
      if(!hint)return;
      hint.dataset.hintText=text;
      hint.dispatchEvent(new CustomEvent('tara:enrollment-hint-state',{detail:{text}}));
    }
    function populateEnrollmentProfiles(preferred=''){
      const profiles=(loadedSettings?.speaker_profiles||[]).filter(profile=>profile.name);
      const suggested=preferred||loadedSettings?.active_profile_id||loadedSettings?.primary_profile_id||'';
      updateEnrollmentSelectorState({
        profiles:[{value:'',label:'＋ New speaker profile'},...profiles.map(profile=>({value:profile.id,label:`${profile.name} · ${profile.language_names.join(', ')}`}))],
        profileId:profiles.some(profile=>profile.id===suggested)?suggested:'',
      });
    }
    function enrolledLanguageCodes(profileId=enrollmentProfileId()){
      const profile=(loadedSettings?.speaker_profiles||[]).find(item=>item.id===profileId);
      return new Set(profile?(profile.languages||[]):[]);
    }
    function updateEnrollmentLanguageState(){
      const profileId=enrollmentProfileId();
      const profile=(loadedSettings?.speaker_profiles||[]).find(item=>item.id===profileId);
      const enrolled=enrolledLanguageCodes(profileId);
      const language=enrollmentLanguageCode();
      const duplicate=Boolean(profileId&&enrolled.has(language));
      const allCodes=Object.keys(loadedSettings?.languages||{});
      const allDone=Boolean(profileId&&allCodes.length&&allCodes.every(code=>enrolled.has(code)));
      setRecordingButtonState({disabled:duplicate||allDone});
      setRecordingButtonAvailability(duplicate||allDone||!Boolean(loadedSettings?.speaker_model?.runtime_available&&loadedSettings?.speaker_model?.numpy_available&&loadedSettings?.speaker_model?.model_available),duplicate||allDone);
      if(allDone){setEnrollmentHint(`${profile.name} already has voice samples for every available language. Choose another profile or create a new one.`);}
      else if(duplicate){setEnrollmentHint(`${profile.name} is already enrolled in ${loadedSettings.languages[language]?.name||language}. Select another language to enroll this voice.`);}
      else {setEnrollmentHint('Choose a language and read the paragraph. Tara will save three samples to this profile.');}
    }
    function selectNextEnrollmentLanguage(profileId, previousLanguage){
      const codes=Object.keys(loadedSettings?.languages||{});
      if(!codes.length)return;
      const profile=(loadedSettings?.speaker_profiles||[]).find(item=>item.id===profileId);
      const pending=(profile?.pending_languages||[]).find(code=>codes.includes(code));
      const enrolled=enrolledLanguageCodes(profileId);
      const previousIndex=Math.max(-1,codes.indexOf(previousLanguage));
      const candidates=previousLanguage?codes.slice(previousIndex+1).concat(codes.slice(0,previousIndex+1)):codes;
      const next=pending||candidates.find(code=>!enrolled.has(code));
      updateEnrollmentSelectorState({language:next||previousLanguage||codes[0]});
      refreshEnrollmentParagraph();
      updateEnrollmentLanguageState();
    }
    function setEnrollmentToggleLabel(label){
      const mount=document.getElementById('startEnrollmentMount');
      mount.dataset.label=label;
      mount.dispatchEvent(new CustomEvent('tara:voice-enrollment-toggle-state',{detail:{label}}));
    }
    function setEnrollmentFlowVisibility(open){
      enrollmentFlowOpen=Boolean(open);
      document.getElementById('startEnrollmentMount')?.dispatchEvent(new CustomEvent('tara:voice-enrollment-flow-state',{detail:{open:enrollmentFlowOpen}}));
    }
    listen(document, 'tara:voice-recording-state',event=>{
      const {mode,starting=false,recording=false,error=''}=event.detail||{};
      if(mode==='handsfree'){
        if(starting){updateVoiceHint('Waiting for microphone permission…');return;}
        if(typeof event.detail?.active==='boolean')handsFreeEnabled=event.detail.active;
        if(recording){busy=true;setSendButtonDisabled(false);updateVoiceHint('Recording… pause when you finish and Tara will reply');}
        else if(event.detail?.processing){updateVoiceHint('Transcribing locally…');}
        else if(handsFreeEnabled){if(!activeJobId){busy=false;setSendButtonDisabled(false);}updateVoiceHint('Hands-free is on · listening for your voice…');}
        else {if(!activeJobId){busy=false;setSendButtonDisabled(false);}updateVoiceHint(error?`Microphone unavailable: ${error}`:undefined);if(error)toast(`Microphone unavailable: ${error}`);}
        return;
      }
      if(mode==='enrollment'){
        enrollmentCapture=Boolean(starting||recording);
        if(starting){setRecordingButtonState({disabled:true,starting:true});setRecordingButtonLabel('Waiting for microphone…');setEnrollmentHint('Waiting for microphone permission. Recording has not started yet.');}
        else if(recording){busy=true;setSendButtonDisabled(false);setRecordingButtonState({disabled:false,starting:false,recording:true});setRecordingButtonLabel(`● Recording sample ${(activeSpeakerEnrollment?.sample_count||0)+1} of 3 · click to stop`);setEnrollmentHint(`Recording is active · sample ${(activeSpeakerEnrollment?.sample_count||0)+1} of 3. Read the paragraph above; click the red button to stop.`);}
        else {enrollmentCapture=false;busy=false;setSendButtonDisabled(false);setRecordingButtonState({disabled:false,starting:false,recording:false});if(error){setRecordingButtonLabel('Start Recording');setEnrollmentHint(error==='No audio was captured. Try recording again.'?error:'Microphone could not start. Check Tara’s microphone permission and try again.');if(error!=='No audio was captured. Try recording again.')toast(`Microphone unavailable: ${error}`);}}
      }else{
        if(starting){busy=true;setSendButtonDisabled(true);updateVoiceHint('Waiting for microphone permission…');}
        else if(recording){busy=true;setSendButtonDisabled(true);updateVoiceHint('Recording voice message… click the mic again when you finish');}
        else {if(!activeJobId){busy=false;setSendButtonDisabled(false);}updateVoiceHint(error==='No audio was captured. Try recording again.'?error:error?'Microphone could not start. Check Tara’s permission and try again.':undefined);if(error&&error!=='No audio was captured. Try recording again.')toast(`Microphone unavailable: ${error}`);}
      }
    });
    listen(document, 'tara:voice-recording-complete',event=>{
      const {blob,mode}=event.detail||{};
      if(!(blob instanceof Blob))return;
      if(mode==='enrollment')setRecordingButtonState({starting:true,disabled:true});
      else { /* React updates the recording button state from the capture event. */ }
      void submitRecording(blob);
    });
    document.getElementById('startEnrollmentMount').addEventListener('tara:voice-enrollment-toggle',async()=>{
      if(enrollmentFlowOpen){
        if(activeSpeakerEnrollment){
          if(recordingButtonLabel().includes('Saving sample')){toast('Wait for this voice sample to finish saving before skipping enrollment.');return;}
          if(!await confirmAction('Skip voice enrollment and discard the current language samples?'))return;
          const enrollment=activeSpeakerEnrollment;
          document.dispatchEvent(new CustomEvent('tara:voice-recording-stop',{detail:{mode:'enrollment',discard:true}}));
          if(recorder?.state==='recording')recorder.stop();
          if(mediaStream){mediaStream.getTracks().forEach(track=>track.stop());mediaStream=null;}
          enrollmentCapture=false;busy=false;setSendButtonDisabled(false);
          try{
            await postJSON('/api/voice/enrollment/cancel',{profile_id:enrollment.profile_id,language:enrollment.language,token:enrollment.token});
            activeSpeakerEnrollment=null;voiceEnrollmentActive=false;setEnrollmentSelectorsDisabled(false);
          updateProfileNameAfterState({showPanel:false});setRecordingButtonState({disabled:false,starting:false,recording:false});setRecordingButtonLabel('Start Recording');await loadSettings();
          }catch(error){toast(error.message);setRecordingButtonState({hidden:false});return;}
        }
        setEnrollmentFlowVisibility(false);setEnrollmentToggleLabel('＋ Start voice enrollment');
        return;
      }
      setEnrollmentFlowVisibility(true);
      setEnrollmentToggleLabel('Skip voice enrollment');
      setRecordingButtonState({hidden:false});
      populateEnrollmentProfiles();
      if(!getEnrollmentSelectorState().languages.length){
        updateEnrollmentSelectorState({languages:Object.entries(loadedSettings?.languages||{}).map(([value,info])=>({value,label:info.name}))});
      }
      selectNextEnrollmentLanguage(enrollmentProfileId(),'');
      updateProfileNameAfterState({showPanel:false});
      setRecordingButtonLabel('Start Recording');
      updateEnrollmentLanguageState();
    });
    async function captureEnrollmentSample(){document.dispatchEvent(new CustomEvent('tara:voice-recording-toggle',{detail:{mode:'enrollment'}}));}
    startRecordingButton.addEventListener('click',async()=>{
      const model=loadedSettings?.speaker_model||{};
      const voiceReady=Boolean(model.runtime_available&&model.numpy_available&&model.model_available);
      if(!voiceReady){
        const missing=[!model.runtime_available&&'sherpa-onnx',!model.numpy_available&&'NumPy',!model.model_available&&'a local speaker .onnx model'].filter(Boolean);
        selectSettingsTab('overview');
        document.querySelectorAll('.readiness-item.blocked').forEach(row=>{row.classList.add('expanded');row.querySelector('.readiness-header')?.setAttribute('aria-expanded','true');});
        toast(`Recording is locked until ${missing.join(', ')} are installed or selected. The Overview now shows the steps.`);return;
      }
      if(enrollmentCapture){document.dispatchEvent(new CustomEvent('tara:voice-recording-stop',{detail:{mode:'enrollment'}}));return;}
      if(activeSpeakerEnrollment){await captureEnrollmentSample();return;}
      try{
        setRecordingButtonState({disabled:true,starting:true});setRecordingButtonLabel('Preparing recording…');
        setEnrollmentHint('Preparing enrollment, then Tara will request microphone access.');
        const targetProfileId=enrollmentProfileId();
        const data=await postJSON('/api/voice/enrollment/start',{profile_id:targetProfileId,name:'',language:enrollmentLanguageCode(),defer_authorization:true});
        activeSpeakerEnrollment={profile_id:data.profile.id,language:data.language,sample_count:data.sample_count||0,token:data.enrollment_token,is_new:!targetProfileId};
        voiceEnrollmentActive=true;setEnrollmentSelectorsDisabled(true);
        await captureEnrollmentSample();
      }catch(error){setRecordingButtonState({disabled:false,starting:false});setRecordingButtonLabel('Start Recording');toast(error.message);}
    });
    function updateProfileNameAfterState(patch){
      const mount=document.getElementById('profileNameAfterMount');
      const current=JSON.parse(mount.dataset.state||'{}');
      const state={...current,...patch};
      mount.dataset.state=JSON.stringify(state);
      mount.dispatchEvent(new CustomEvent('tara:profile-name-after-state',{detail:state}));
    }
    document.getElementById('profileNameAfterMount').addEventListener('tara:profile-name-save',async()=>{
      const field=document.getElementById('profileNameAfterInput');
      const isNew=Boolean(activeSpeakerEnrollment?.is_new);
      if(isNew&&!field.value.trim()){field.focus();toast('Enter a name for this voice profile.');return;}
      const firstUser=isNew&&!loadedSettings?.admin?.configured;
      const password=firstUser?'':document.getElementById('saveAdminPassword').value;
      const initialPassword=firstUser?document.getElementById('saveInitialPassword').value:'';
      const confirmPassword=firstUser?document.getElementById('saveConfirmPassword').value:'';
      if(firstUser&&(initialPassword.length<8||initialPassword!==confirmPassword)){toast('Enter matching admin passwords with at least 8 characters.');return;}
      if(!firstUser&&!password){document.getElementById('saveAdminPassword').focus();toast('Enter the admin password to save this voice profile.');return;}
      try{
        const profileId=activeSpeakerEnrollment.profile_id;
        const previousLanguage=activeSpeakerEnrollment.language;
        await postJSON('/api/voice/profiles/name',{profile_id:profileId,name:isNew?field.value:'',token:activeSpeakerEnrollment.token,password,initial_password:initialPassword,confirm_password:confirmPassword});
        activeSpeakerEnrollment=null;voiceEnrollmentActive=false;setEnrollmentSelectorsDisabled(false);
        updateProfileNameAfterState({showPanel:false});document.getElementById('profileNameAfterInput').value='';
        await loadSettings();populateEnrollmentProfiles(profileId);selectNextEnrollmentLanguage(profileId,previousLanguage);
        setRecordingButtonState({hidden:false});setRecordingButtonLabel('Start Recording');
        toast(`Saved ${loadedSettings.languages[previousLanguage].name}. The next available language is selected.`);
      }
      catch(error){toast(error.message);}
    });
    attachmentInput.addEventListener('tara:attachments-validated',event=>{
      const files=event.detail?.files;
      if(!Array.isArray(files))return;
      selectedAttachments.push(...files);
      renderAttachmentTray();
    });
    document.getElementById('composer').addEventListener('tara:composer-submit-request', event => {
      if(busy&&selectedAttachments.length){toast('Wait for the current reply to finish before sending attachments.');return;}
      const value = typeof event.detail?.text === 'string' ? event.detail.text : inputEl.value;
      const attachments=selectedAttachments.splice(0);renderAttachmentTray();sendText(value,attachments);
    });
    document.getElementById('composer').addEventListener('submit', event => {
      event.preventDefault();
      if(optionalNode('composerSubmitBridgeMount')?.dataset.reactComposerSubmit==='true')return;
      if(busy&&selectedAttachments.length){toast(turnStarting?'Wait for Tara’s reply to start before sending attachments.':'Wait for the current reply to finish before sending attachments.');return;}
      const value=inputEl.value;const attachments=selectedAttachments.splice(0);renderAttachmentTray();inputEl.value='';inputEl.style.height='auto';sendText(value,attachments);
    });
    sendButton.addEventListener('tara:cancel-current-work', () => cancelCurrentWork());

    function setThemeControlValue(theme,saving=false){
      const select=document.getElementById('themeSelect');
      const mount=document.getElementById('appearanceSettingsMount');
      if(mount){mount.dataset.theme=theme;mount.dataset.themeSaving=String(saving);}
      if(!select)return;
      select.value=theme;
      select.dispatchEvent(new CustomEvent('tara:theme-state',{detail:{theme,saving}}));
    }

    async function loadPreferences() {
      const response = await fetch('/api/preferences', {cache:'no-store'});
      const data = await response.json();
      if (!response.ok) throw new Error(data.error || 'Could not load reply style.');
      responseMode.value = data.response_mode === 'formal' ? 'formal' : 'casual';
      const theme=data.theme||'system';setThemeControlValue(theme);
      responseMode.dispatchEvent(new CustomEvent('tara:preferences-loaded'));
      await syncActiveUser(data.user_id);
    }

    async function submitRecording(blob) {
      const wasSteering = Boolean(activeJobId);
      let workingConversationId=null;
      busy = true; setSendButtonDisabled(false); transcribingAudio = true;
      document.dispatchEvent(new CustomEvent('tara:voice-recording-processing',{detail:{processing:true}}));
      updateVoiceHint();
      updateVoiceHint('Transcribing locally…');
      try {
        if (voiceEnrollmentActive) {
          if (!activeSpeakerEnrollment) throw new Error('Start or resume a voice enrollment from Settings first.');
          const enrollment = activeSpeakerEnrollment;
          let data,responseOk=true,responseError='';
          if(document.getElementById('voiceTranscriptionMount')?.dataset.reactVoiceTranscription==='true'){
            data=await new Promise((resolve,reject)=>document.dispatchEvent(new CustomEvent('tara:voice-turn-request',{detail:{kind:'enrollment',blob,profileId:enrollment.profile_id,language:enrollment.language,token:enrollment.token,resolve,reject}})));
            responseOk=data._responseOk!==false;responseError=data._responseError||'';
          }else{
            const query = `profile_id=${encodeURIComponent(enrollment.profile_id)}&language=${encodeURIComponent(enrollment.language)}&token=${encodeURIComponent(enrollment.token)}`;
            const response = await fetch(`/api/voice/enrollment/sample?${query}`, {method:'POST', headers:{'Content-Type':blob.type}, body:blob});
            data = await response.json();responseOk=response.ok;responseError=data.error||'';
          }
          if (!responseOk) throw new Error(responseError || 'Could not save this voice sample.');
          if (data.complete) {
            if(data.needs_save){
              voiceEnrollmentActive=false;micButton.disabled=true;handsFreeButton.disabled=true;
              const isNew=Boolean(enrollment.is_new);
              const firstUser=isNew&&!loadedSettings?.admin?.configured;
              setEnrollmentHint(isNew?'Voice samples recorded. Name this profile and set its admin authorization to save.':'Voice samples recorded. Enter the admin password to save this language to the selected profile.');
              updateProfileNameAfterState({showPanel:true,showProfileName:isNew,showInitialAdmin:firstUser,showAdminPassword:!firstUser,explanation:isNew?'All three samples are recorded. Save the voice profile and its admin authorization together.':'All three samples are recorded. Confirm admin access to add this language to the selected profile.',label:isNew?'Save profile':'Save language to profile'});
              setRecordingButtonState({hidden:true});(isNew?document.getElementById('profileNameAfterInput'):document.getElementById('saveAdminPassword')).focus();
              toast(isNew?'Voice samples recorded. Name the profile and set its admin authorization to save.':'Voice samples recorded. Confirm admin access to save this language.');
            }else{
              activeSpeakerEnrollment=null;voiceEnrollmentActive=false;await loadSettings();toast(`${data.profile.name} - ${loadedSettings.languages[data.language].name} is enrolled.`);
            }
          }else{
            enrollment.sample_count=data.sample_count;
            const info=loadedSettings.languages[data.language];
            setEnrollmentHint(`Sample ${data.sample_count} of 3 saved. Read the paragraph again for sample ${data.sample_count+1}.`);
            setRecordingButtonState({hidden:false});setRecordingButtonLabel(`Record sample ${data.sample_count+1} of 3`);
            toast(`Voice sample ${data.sample_count} of 3 saved.`);
          }
          return;
        }
        if(!handsFreeEnabled){
          let data;
          if(document.getElementById('voiceTranscriptionMount')?.dataset.reactVoiceTranscription==='true'){
            data=await new Promise((resolve,reject)=>document.dispatchEvent(new CustomEvent('tara:voice-transcription-request',{detail:{blob,resolve,reject}})));
          }else{
            const response=await fetch('/api/transcribe',{method:'POST',headers:{'Content-Type':blob.type},body:blob});
            data=await response.json();if(!response.ok)throw new Error(data.error||'Transcription failed.');
          }
          if(cancelRequested)return;
          await syncActiveUser(data.user_id);
          voiceDraftPending=true;
          busy=false;transcribingAudio=false;setSendButtonDisabled(false);
          document.getElementById('composerInputMount').dispatchEvent(new CustomEvent('tara:composer-transcript',{detail:{text:data.transcript}}));
          updateVoiceHint('Review or edit the transcript, then press Send.');
          return;
        }
        if (wasSteering) {
          let data,responseOk=true,responseError='';
          if(document.getElementById('voiceTranscriptionMount')?.dataset.reactVoiceTranscription==='true'){
            data=await new Promise((resolve,reject)=>document.dispatchEvent(new CustomEvent('tara:voice-turn-request',{detail:{kind:'interrupt',blob,jobId:activeJobId,conversationId:activeConversationId,handsFree:handsFreeEnabled,resolve,reject}})));
            responseOk=data._responseOk!==false;responseError=data._responseError||'';
          }else{
            const response = await fetch(`/api/interrupt-voice?job_id=${encodeURIComponent(activeJobId)}&conversation_id=${encodeURIComponent(activeConversationId)}`, {method:'POST', headers:{'Content-Type':blob.type,'X-Tara-Hands-Free':String(handsFreeEnabled)}, body:blob});
            data = await response.json();
            responseOk=response.ok;responseError=data.error||'';
          }
          if(cancelRequested)return;
          if(data.ignored){if(data.message)toast(data.message);return;}
          if(!responseOk)throw new Error(responseError||'Could not send your update to Tara.');
          if (data.job_id) {
            await syncActiveUser(data.user_id);
            activeConversationId=data.conversation_id||activeConversationId;
            await loadPreferences().catch(() => {});
            activeTurnPair=await makeTurnPair();
            await makeMessage('user', data.transcript);
            const assistant=await makeMessage('assistant');
            syncConversationNavigator();
            activeAssistant=assistant;activeJobId=data.job_id;workingConversationId=activeConversationId;
            setConversationWorking(workingConversationId,true);
            await flushPendingDirections(data.job_id);
            await followJob(data.job_id,assistant);
            await refreshActiveConversationHistory();
            return;
          }
          await makeMessage('user', data.transcript);
          syncConversationNavigator();
          if (activeAssistant) addWork(activeAssistant, `You added: ${data.transcript}`);
          return;
        }
        let data,responseOk=true,responseError='';
        if(document.getElementById('voiceTranscriptionMount')?.dataset.reactVoiceTranscription==='true'){
          data=await new Promise((resolve,reject)=>document.dispatchEvent(new CustomEvent('tara:voice-turn-request',{detail:{kind:'voice',blob,conversationId:activeConversationId,handsFree:true,resolve,reject}})));
          responseOk=data._responseOk!==false;responseError=data._responseError||'';
        }else{
          const response = await fetch(`/api/voice?conversation_id=${encodeURIComponent(activeConversationId)}`, {method:'POST', headers:{'Content-Type':blob.type,'X-Tara-Hands-Free':'true'}, body:blob});
          data = await response.json();responseOk=response.ok;responseError=data.error||'';
        }
        if(!responseOk)throw new Error(responseError||'Transcription failed.');
        if(cancelRequested)return;
        if(data.ignored){if(data.message)toast(data.message);return;}
        await syncActiveUser(data.user_id);
        activeConversationId=data.conversation_id||activeConversationId;
        await loadPreferences().catch(() => {});
        activeTurnPair=await makeTurnPair();
        await makeMessage('user', data.transcript);
        const assistant = await makeMessage('assistant');
        syncConversationNavigator();
        activeAssistant = assistant; activeJobId = data.job_id;
        workingConversationId=activeConversationId;
        setConversationWorking(workingConversationId,true);
        await flushPendingDirections(data.job_id);
        await followJob(data.job_id, assistant);
        await refreshActiveConversationHistory();
      } catch (error) { if(activeAssistant)revealAssistantMessageControls(activeAssistant);toast(error.message); }
      finally {
        if(workingConversationId)setConversationWorking(workingConversationId,false);
        transcribingAudio = false; busy = Boolean(activeJobId); setSendButtonDisabled(false);
        document.dispatchEvent(new CustomEvent('tara:voice-recording-processing',{detail:{processing:false}}));
        if(!activeJobId)cancelRequested=false;
        updateVoiceHint(handsFreeEnabled ? 'Hands-free is on · listening for your voice…' : undefined);
      }
    }
    function startUtterance() {
      if (!handsFreeEnabled || transcribingAudio || recorder || !mediaStream) return;
      try {
        const mime = MediaRecorder.isTypeSupported('audio/webm;codecs=opus') ? 'audio/webm;codecs=opus' : '';
        const current = new MediaRecorder(mediaStream, mime ? {mimeType:mime} : undefined);
        const chunks = [];
        recorder = current; discardRecording = false; busy = true; setSendButtonDisabled(false);
        updateVoiceHint();
        current.ondataavailable = event => { if (event.data.size) chunks.push(event.data); };
        current.onstop = async () => {
          const wasDiscarded = discardRecording || !handsFreeEnabled;
          if (recorder === current) recorder = null;
          if (wasDiscarded) { busy = Boolean(activeJobId); setSendButtonDisabled(false); updateVoiceHint(); return; }
          const blob = new Blob(chunks, {type: current.mimeType || 'audio/webm'});
          if (!blob.size) { busy = Boolean(activeJobId); setSendButtonDisabled(false); updateVoiceHint('I didn’t catch that. Listening again…'); return; }
          transcribingAudio = true;
          await submitRecording(blob);
        };
        current.start();
        voiceStartedAt = Date.now(); lastVoiceAt = voiceStartedAt;
        handsFreeButton.classList.add('recording');
        updateVoiceHint('Recording… pause when you finish and Tara will reply');
        } catch (error) { busy = false; setSendButtonDisabled(false); toast(`Could not start recording: ${error.message}`); }
    }
    function stopHandsFree() {
      if(document.getElementById('voiceTranscriptionMount')?.dataset.reactVoiceTranscription==='true'){
        handsFreeEnabled=false;document.dispatchEvent(new CustomEvent('tara:voice-recording-stop',{detail:{mode:'handsfree',discard:true}}));updateVoiceHint();return;
      }
      handsFreeEnabled = false;
      clearInterval(vadTimer); vadTimer = null;
      handsFreeButton.classList.remove('recording');
      handsFreeButton.classList.remove('active');
      handsFreeButton.setAttribute('aria-pressed', 'false');
      handsFreeButton.title = 'Start hands-free conversation';
      handsFreeButton.setAttribute('aria-label', 'Start hands-free conversation');
      if (recorder && recorder.state === 'recording') { discardRecording = true; recorder.stop(); }
      if (mediaStream) { mediaStream.getTracks().forEach(track => track.stop()); mediaStream = null; }
      if (audioContext) { audioContext.close().catch(() => {}); audioContext = null; analyser = null; }
      updateVoiceHint();
    }
    async function startHandsFree() {
      if(document.getElementById('voiceTranscriptionMount')?.dataset.reactVoiceTranscription==='true'){
        document.dispatchEvent(new CustomEvent('tara:voice-recording-toggle',{detail:{mode:'handsfree'}}));return;
      }
      try {
        audioContext = new (window.AudioContext || window.webkitAudioContext)();
        await audioContext.resume();
        mediaStream = await requestMicrophoneStream({audio:{echoCancellation:true, noiseSuppression:true, autoGainControl:true}});
        const source = audioContext.createMediaStreamSource(mediaStream);
        analyser = audioContext.createAnalyser(); analyser.fftSize = 2048; source.connect(analyser);
        const samples = new Float32Array(analyser.fftSize);
        handsFreeEnabled = true;
        handsFreeButton.classList.add('active'); handsFreeButton.setAttribute('aria-pressed', 'true');
        handsFreeButton.title = 'Stop hands-free conversation'; handsFreeButton.setAttribute('aria-label', 'Stop hands-free conversation');
        updateVoiceHint('Hands-free is on · listening for your voice…');
        vadTimer = setInterval(() => {
          if (!handsFreeEnabled || transcribingAudio || !analyser) return;
          analyser.getFloatTimeDomainData(samples);
          let energy = 0;
          for (const sample of samples) energy += sample * sample;
          const rms = Math.sqrt(energy / samples.length);
          const now = Date.now();
          if (rms > 0.022) {
            if (!voiceStartedAt) voiceStartedAt = now;
            lastVoiceAt = now;
            if (now - voiceStartedAt >= 100 && !recorder) startUtterance();
          } else if (!recorder && now - lastVoiceAt > 180) {
            voiceStartedAt = 0;
          }
          if (recorder && recorder.state === 'recording' && now - lastVoiceAt > 1150 && now - voiceStartedAt > 450) {
            busy = true; handsFreeButton.classList.remove('recording');
            updateVoiceHint('Transcribing locally…');
            recorder.stop();
            voiceStartedAt = 0;
          }
        }, 50);
      } catch (error) {
        stopHandsFree();
        toast(`Microphone unavailable: ${error.message}`);
      }
    }
    micButton.addEventListener('click', async () => {
      if(micButton.dataset.reactRecording==='true'){document.dispatchEvent(new CustomEvent('tara:voice-recording-toggle',{detail:{mode:'mic'}}));return;}
      if (busy && !activeJobId) return;
      if (handsFreeEnabled) stopHandsFree();
      document.dispatchEvent(new CustomEvent('tara:voice-recording-toggle',{detail:{mode:'mic'}}));
    });
    handsFreeButton.addEventListener('click', () => {
      if (handsFreeEnabled) stopHandsFree();
      else startHandsFree();
    });

    const jumpLatestButton = document.getElementById('jumpLatestButton');
    jumpLatestButton.addEventListener('tara:jump-to-latest', () => { scrollToBottom(); inputEl.focus(); });
    chatScroll.addEventListener('scroll', () => {
      const away = chatScroll.scrollHeight - chatScroll.scrollTop - chatScroll.clientHeight > 100;
      jumpLatestButton.classList.toggle('visible', away);
      updateCurrentConversationBookmark();
    }, {passive:true});
    listen(window, 'resize',layoutConversationNavigator,{passive:true});
    if('ResizeObserver' in window){
      const navigatorResizeObserver=new ResizeObserver(layoutConversationNavigator);
      navigatorResizeObserver.observe(document.querySelector('.topbar'));
      navigatorResizeObserver.observe(document.querySelector('.composer-wrap'));
    }

    async function loadHistory(conversationId=activeConversationId) {
      let data;
      const reactConversationList=document.querySelector('[data-react-conversation-list="true"]');
      if(reactConversationList){
        data=await new Promise((resolve,reject)=>document.dispatchEvent(new CustomEvent('tara:conversation-history-load-request',{detail:{id:conversationId,resolve,reject}})));
      }else{
        const response = await fetch(`/api/history?conversation_id=${encodeURIComponent(conversationId)}`);
        data = await response.json();
        if (!response.ok) throw new Error(data.error || 'Could not load conversation history.');
      }
      if(data?.stale)return;
      const historyMount=document.getElementById('conversationHistoryMount');
      if(historyMount?.dataset.reactConversationHistory==='true'){
        setWelcomeVisible(!data.messages.length);
        await new Promise(resolve=>historyMount.dispatchEvent(new CustomEvent('tara:conversation-history-render',{detail:{messages:data.messages,conversationId,resolve}})));
        activeTurnPair=null;syncConversationNavigator();scrollToBottom();return;
      }
      if(!data.messages.length)setWelcomeVisible(true);
      for (const entry of data.messages) {
        activeTurnPair=makeTurnPair({id:entry.id,createdAt:entry.created_at,conversationId});
        makeMessage('user', entry.user);
        const assistant = makeMessage('assistant');
        assistant._workMount.dataset.historyActions=JSON.stringify(entry.actions||[]);
        renderRichReply(assistant._reply,entry.assistant);
        setWorkDuration(assistant,entry.duration_seconds||0);
        setWorkStatus(assistant, entry.actions.length ? 'Completed actions' : 'Conversation');
        setWorkOpen(assistant,false);
        revealAssistantMessageControls(assistant);
        setReplyVersions(activeTurnPair,entry);
      }
      activeTurnPair=null;
      syncConversationNavigator();
      scrollToBottom();
    }
    async function init() {
      try {
        await loadPreferences();
        await loadSettings();
        await waitForReactConversationList();
        await refreshConversations();
        activeConversationId=crypto.randomUUID().replaceAll('-','');
        clearChatMessages();
        showChatWorkspace();
        renderConversationList();
      } catch (error) {
        toast(error.message);
      }
    }
    listen(document, 'tara:settings-refresh-request',()=>loadSettings().catch(error=>toast(error.message)));
    init();


    (() => {
      const shell = document.getElementById('appShell');
      const handle = document.getElementById('sidebarResizeHandle');
      if (!shell || !handle) return;
      const storageKey = 'tara.sidebar.width.v1';
      const defaultWidth = Number.parseFloat(getComputedStyle(shell).getPropertyValue('--sidebar-width')) || 250;
      const minWidth = defaultWidth;
      const maxWidth = defaultWidth * 2;
      const clampWidth = value => Math.max(minWidth, Math.min(maxWidth, value));
      const applyWidth = value => {
        const width = clampWidth(value);
        shell.style.setProperty('--sidebar-width', String(width) + 'px');
        document.documentElement.style.setProperty('--sidebar-width', String(width) + 'px');
        handle.setAttribute('aria-valuemin', String(minWidth));
        handle.setAttribute('aria-valuemax', String(maxWidth));
        handle.setAttribute('aria-valuenow', String(Math.round(width)));
        return width;
      };
      const savedWidth = Number(localStorage.getItem(storageKey));
      if (Number.isFinite(savedWidth) && savedWidth > 0) applyWidth(savedWidth);
      let dragStartX = 0;
      let dragStartWidth = defaultWidth;
      handle.addEventListener('pointerdown', event => {
        if (event.button !== 0 || shell.classList.contains('sidebar-collapsed')) return;
        dragStartX = event.clientX;
        dragStartWidth = Number.parseFloat(getComputedStyle(shell).getPropertyValue('--sidebar-width')) || defaultWidth;
        handle.setPointerCapture(event.pointerId);
        shell.classList.add('is-resizing-sidebar');
        document.body.classList.add('is-resizing-sidebar');
        event.preventDefault();
      });
      handle.addEventListener('pointermove', event => {
        if (!handle.hasPointerCapture(event.pointerId)) return;
        applyWidth(dragStartWidth + event.clientX - dragStartX);
      });
      const finishResize = event => {
        if (!handle.hasPointerCapture(event.pointerId)) return;
        handle.releasePointerCapture(event.pointerId);
        shell.classList.remove('is-resizing-sidebar');
        document.body.classList.remove('is-resizing-sidebar');
        localStorage.setItem(storageKey, shell.style.getPropertyValue('--sidebar-width'));
      };
      handle.addEventListener('pointerup', finishResize);
      handle.addEventListener('pointercancel', finishResize);
      handle.addEventListener('keydown', event => {
        const current = Number.parseFloat(getComputedStyle(shell).getPropertyValue('--sidebar-width')) || defaultWidth;
        let next = current;
        if (event.key === 'ArrowRight') next = current + 10;
        else if (event.key === 'ArrowLeft') next = current - 10;
        else if (event.key === 'Home') next = minWidth;
        else if (event.key === 'End') next = maxWidth;
        else return;
        event.preventDefault();
        applyWidth(next);
        localStorage.setItem(storageKey, shell.style.getPropertyValue('--sidebar-width'));
      });
    })();

  return () => { for (const dispose of disposers.reverse()) dispose() }
}
