const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');

const app = fs.readFileSync(path.resolve(__dirname, '../../frontend/src/App.tsx'), 'utf8');
const list = fs.readFileSync(path.resolve(__dirname, '../../frontend/src/ConversationList.tsx'), 'utf8');
const progress = fs.readFileSync(path.resolve(__dirname, '../../frontend/src/MessageWorkProgress.tsx'), 'utf8');
const legacy = fs.readFileSync(path.resolve(__dirname, '../../tara/web/index.html'), 'utf8');

test('packaged chat sidebar is rendered through its React-owned parent component', () => {
  assert.match(app, /const chatSidebarContent = legacyDocument\.getElementById\('chatSidebarContent'\)/);
  assert.match(app, /chatSidebarContent && chatSidebarContent !== mountedChatSidebarContent/);
  assert.match(app, /conversationListRoot = createRoot\(chatSidebarContent\)/);
  assert.match(app, /JSON\.parse\(existingList\?\.dataset\.conversationState/);
  assert.match(app, /<ConversationListErrorBoundary><ChatSidebarContent initialState=\{initialConversationState\} \/><\/ConversationListErrorBoundary>/);
  assert.match(list, /export function ConversationListMount/);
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
  assert.match(list, /aria-label=\{ariaLabel\}/);
  assert.match(list, /setState\(current => \(\{ \.\.\.current, conversations \}\)\)/);
});

test('conversation list loads after preferences settle and rejects stale responses', () => {
  assert.match(legacy, /await loadPreferences\(\);\s*await loadSettings\(\);\s*await refreshConversations\(\);/);
  assert.doesNotMatch(legacy, /tara:conversation-list-react-ready/);
  assert.match(list, /const generation = \+\+loadGeneration\.current/);
  assert.match(list, /generation === loadGeneration\.current/);
  assert.doesNotMatch(list, /void loadConversations\(\)/);
});

test('chat and video lists ignore each other’s bubbled state events', () => {
  assert.match(list, /if \(event\.target !== mount\) return/);
  assert.match(legacy, /list\.dispatchEvent\(new CustomEvent\('tara:conversation-list-state'/);
});

test('conversation deletion releases a per-row lock and waits for sidebar refresh', () => {
  assert.match(list, /deletingIdsRef\.current\.has\(conversation\.id\)/);
  assert.match(list, /deletingIdsRef\.current\.delete\(conversation\.id\)/);
  assert.match(list, /await new Promise<void>\(\(resolve, reject\)/);
  assert.match(list, /refreshComplete:\s*\{/);
  assert.match(legacy, /await refreshConversations\(\);refreshComplete\?\.resolve\?\.\(\)/);
  assert.match(legacy, /refreshComplete\?\.reject\?\.\(error instanceof Error\?error:new Error\(String\(error\)\)\)/);
});

test('a React row-render failure is reported without rendering conversation contents into logs', () => {
  assert.match(list, /export class ConversationListErrorBoundary/);
  assert.match(list, /Tara conversation list render failed/);
  assert.match(list, /role="alert">Couldn’t display saved conversations/);
});

test('conversation rows have one React owner and are never appended imperatively', () => {
  assert.match(list, /setState\(current => \(\{ \.\.\.current, conversations \}\)\)/);
  assert.match(list, /state\.conversations\.map\(conversation =>/);
  assert.doesNotMatch(list, /appendDomFallback|mount\.append\(/);
});

test('saved progress displays recorded actions and never labels a completed history turn as starting', () => {
  assert.match(progress, /items: actions\.flatMap\(historyActionText\)/);
  assert.match(progress, /status: actions\.length \? 'Completed actions' : 'No actions recorded'/);
  assert.match(progress, /status: historyActions\.length \? 'Completed actions' : 'No actions recorded'/);
});
