const test = require('node:test');
const assert = require('node:assert/strict');
const createVideoProjectsUI = require('../../tara/web/video-projects.js');

class Node {
  constructor(id = '') { this.id = id; this.children = []; this.listeners = {}; this.attributes = {}; this.dataset = {}; this.hidden = false; this.value = ''; this.textContent = ''; }
  append(...nodes) { this.children.push(...nodes); }
  replaceChildren(...nodes) { this.children = nodes; }
  addEventListener(type, listener) { this.listeners[type] = listener; }
  setAttribute(name, value) { this.attributes[name] = value; }
  focus() { this.focused = true; }
}

const character = {
  id: 'c1', name: 'Mina', description: 'Short black hair and a red coat.',
  dialogue_style: 'Warm and curious', voice_name: 'Ava', voice_description: 'Low and calm.',
  image_guidance: 'Soft window light.',
  video_specs: { aspect_ratio: '9:16', frame_rate: '30', resolution: '448p', style: 'Natural handheld' },
};

function fixture() {
  const ids = ['videoCharacterList','videoCharacterAdd','videoCharacterEmpty','studioCharactersContent',
    'videoCharacterDetailsContent','videoCharacterFormContent','videoCharacterDetailsTitle','videoCharacterDetails',
    'videoCharacterName','videoCharacterDescription','videoCharacterDialogue','videoCharacterVoiceName',
    'videoCharacterVoiceDescription','videoCharacterImageGuidance','videoCharacterAspect','videoCharacterFps',
    'videoCharacterResolution','videoCharacterStyle','videoCharacterFormTitle','videoCharacterForm'];
  const nodes = Object.fromEntries(ids.map(id => [id, new Node(id)]));
  const submit = new Node('submit');
  nodes.videoCharacterForm.querySelector = () => submit;
  const document = {
    getElementById: id => { if (!nodes[id]) throw new Error(`Missing ${id}`); return nodes[id]; },
    createElement: tag => new Node(tag),
  };
  const ui = createVideoProjectsUI({ document, fetch: async () => ({ ok: true, json: async () => ({ characters: [character] }) }), postJSON: async () => ({}) });
  return { ui, nodes, submit };
}

test('Characters gallery shows saved profiles only and opens details on selection', async () => {
  const { ui, nodes } = fixture();
  await ui.showCharacterGallery();
  assert.equal(nodes.videoCharacterList.children.length, 2); // Add tile and one saved profile.
  assert.equal(nodes.videoCharacterEmpty.hidden, true);
  assert.equal(nodes.videoCharacterFormContent.hidden, true);
  const wrapper = nodes.videoCharacterList.children[1];
  const card = wrapper.children[0];
  assert.equal(card.children[0].textContent, 'Mina');
  assert.equal(wrapper.children[1].children[0].textContent, '⋮');
  assert.deepEqual(wrapper.children[1].children[1].children.map(action => action.textContent), ['Rename', 'Download', 'Move to Bin']);
  card.listeners.click();
  assert.equal(nodes.studioCharactersContent.hidden, true);
  assert.equal(nodes.videoCharacterDetailsContent.hidden, false);
  const pairs = nodes.videoCharacterDetails.children;
  assert.deepEqual(pairs.slice(0, 4).map(item => item.textContent), ['Visual identity', character.description, 'Dialogue style', character.dialogue_style]);
  assert.ok(pairs.some(item => item.textContent === 'Voice direction'));
  assert.ok(pairs.some(item => item.textContent === 'Image-generation guidance'));
  assert.ok(pairs.some(item => item.textContent === '9:16'));
  assert.ok(pairs.some(item => item.textContent === '30 fps'));
});

test('Add and edit open the profile form with blank or saved values, and cancel returns to the right view', async () => {
  const { ui, nodes, submit } = fixture();
  await ui.showCharacterGallery();
  ui.showCharacterForm();
  assert.equal(nodes.videoCharacterFormContent.hidden, false);
  assert.equal(nodes.videoCharacterFormTitle.textContent, 'Add Character');
  assert.equal(nodes.videoCharacterName.value, '');
  assert.equal(submit.textContent, 'Save character configuration');
  ui.cancelCharacterForm();
  assert.equal(nodes.studioCharactersContent.hidden, false);
  ui.showCharacterForm(character);
  assert.equal(nodes.videoCharacterName.value, 'Mina');
  assert.equal(nodes.videoCharacterVoiceName.value, 'Ava');
  assert.equal(nodes.videoCharacterImageGuidance.value, 'Soft window light.');
  assert.equal(nodes.videoCharacterAspect.value, '9:16');
  assert.equal(nodes.videoCharacterResolution.value, '448p');
  assert.equal(nodes.videoCharacterFormTitle.textContent, 'Edit Mina');
  assert.equal(submit.textContent, 'Update character configuration');
  ui.cancelCharacterForm();
  assert.equal(nodes.videoCharacterDetailsContent.hidden, false);
});
