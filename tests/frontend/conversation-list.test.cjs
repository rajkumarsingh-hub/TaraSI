const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');

const app = fs.readFileSync(path.resolve(__dirname, '../../frontend/src/App.tsx'), 'utf8');
const list = fs.readFileSync(path.resolve(__dirname, '../../frontend/src/ConversationList.tsx'), 'utf8');

test('packaged chat sidebar mounts the React list directly on its existing list element', () => {
  assert.match(app, /const conversationList = legacyDocument\.getElementById\('conversationList'\)/);
  assert.match(app, /conversationList && conversationList !== mountedConversationList/);
  assert.match(app, /mountedConversationList = conversationList/);
  assert.match(app, /conversationListRoot = createRoot\(conversationList\)/);
  assert.match(app, /conversationListRoot\.render\(<ConversationListErrorBoundary><ConversationList mount=\{conversationList\} \/><\/ConversationListErrorBoundary>\)/);
  assert.doesNotMatch(app, /ChatSidebarContent/);
});

test('conversation records render as accessible, selectable title rows', () => {
  assert.match(list, /state\.conversations\.map\(conversation =>/);
  assert.match(list, /role="listitem" className=\{`conversation-row/);
  assert.match(list, /className="conversation-link" title=\{title\}/);
  assert.match(list, /request\('tara:conversation-row-open', conversation\.id\)/);
});

test('conversation loading accepts only the conversations array and reports its count accessibly', () => {
  assert.match(list, /normalizeListState\(\{ conversations: data\.conversations \}\)\.conversations/);
  assert.match(list, /setState\(normalizeListState\(\(event as CustomEvent<unknown>\)\.detail\)\)/);
  assert.match(list, /Array\.isArray\(candidate\.workingIds\)/);
  assert.match(list, /mount\.setAttribute\('aria-label', `Conversations \(\$\{conversations\.length\}\)`\)/);
  assert.match(list, /setState\(current => \(\{ \.\.\.current, conversations \}\)\)/);
});

test('a React row-render failure is reported without rendering conversation contents into logs', () => {
  assert.match(list, /export class ConversationListErrorBoundary/);
  assert.match(list, /Tara conversation list render failed/);
  assert.match(list, /role="alert">Couldn’t display saved conversations/);
});

test('loaded titles get an accessible DOM fallback when React leaves the row host empty', () => {
  assert.match(list, /function appendDomFallback\(mount: HTMLElement, conversations: Conversation\[\]\)/);
  assert.match(list, /if \(appendDomFallback\(mount, conversations\)\)/);
  assert.match(list, /button\.textContent = button\.title/);
  assert.match(list, /dispatchBridgeEvent\(doc, 'tara:conversation-row-open'/);
  assert.match(list, /rendered .* title rows with the DOM fallback/);
});
