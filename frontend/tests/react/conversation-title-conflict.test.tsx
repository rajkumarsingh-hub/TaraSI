import { describe, expect, it } from 'vitest'
import {
  binnedConversationIds,
  conversationTitleConflictLocation,
  conversationTitleConflictMessage,
  planBinRestoreRenames,
} from '../../src/conversationTitleConflict'
import { readVideoConversationBin } from '../../src/videoConversationBin'

function storage(entries: Record<string, unknown>): Storage {
  return {
    getItem: (key: string) => key in entries ? JSON.stringify(entries[key]) : null,
  } as Storage
}

describe('conversation title conflict location', () => {
  it('names the Bin for a binned video conversation hidden from libraries', () => {
    const store = storage({ 'tara.video.conversation-bin.v1': [{ id: 'abc', title: 'Rain', kind: 'video', deleted_at: 1 }] })
    expect(conversationTitleConflictLocation('abc', 'video', store)).toBe('the Bin')
    expect(conversationTitleConflictMessage('Rain', 'the Bin')).toContain('already exists in the Bin')
  })
  it('names the video library, chat, storyboards and stale-library fallback', () => {
    const store = storage({
      'tara.video.conversation-libraries.v1': [{ id: 'lib1', name: 'Rhymes' }],
      'tara.video.conversation-library-memberships.v1': { a: 'lib1', b: 'deleted-lib' },
    })
    expect(conversationTitleConflictLocation('a', 'video', store)).toBe('the “Rhymes” video library')
    expect(conversationTitleConflictLocation('b', 'video', store)).toBe('the Recent video library')
    expect(conversationTitleConflictLocation('c', 'chat', store)).toBe('Chat conversations')
    expect(conversationTitleConflictLocation('d', 'video', store, ['d'])).toBe('Storyboards')
  })
})

describe('bin titles', () => {
  it('allows several binned projects with the same name, keyed by unique id', () => {
    const store = storage({ 'tara.video.conversation-bin.v1': [
      { id: 'one', title: 'Rain', kind: 'video', deleted_at: 1 },
      { id: 'two', title: 'Rain', kind: 'video', deleted_at: 2 },
    ] })
    expect(readVideoConversationBin(store).map(item => item.id)).toEqual(['one', 'two'])
    expect(binnedConversationIds(store)).toEqual(['one', 'two'])
  })
})

describe('planBinRestoreRenames', () => {
  const libraries = [{ id: 'lib1', name: 'Rhymes' }, { id: 'lib2', name: 'Stories' }]
  const restored = { id: 'restored', title: 'Rain', kind: 'video' }

  it('renames the existing same-library project to Name (1); restored keeps its name', () => {
    const renames = planBinRestoreRenames({
      restored,
      conversations: [restored, { id: 'existing', title: 'Rain', kind: 'video' }],
      binnedIds: ['restored'],
      memberships: { restored: 'lib1', existing: 'lib1' },
      libraries,
    })
    expect(renames).toEqual([{ id: 'existing', fromTitle: 'Rain', toTitle: 'Rain (1)' }])
  })

  it('uses the next counter when Name (1) already exists outside the Bin', () => {
    const renames = planBinRestoreRenames({
      restored,
      conversations: [
        restored,
        { id: 'existing', title: 'rain', kind: 'video' },
        { id: 'counter', title: 'Rain (1)', kind: 'video' },
        { id: 'counter2', title: 'Rain (2)', kind: 'chat' },
      ],
      binnedIds: ['restored'],
      memberships: { restored: 'lib1', existing: 'lib1', counter: 'lib2' },
      libraries,
    })
    expect(renames).toEqual([{ id: 'existing', fromTitle: 'rain', toTitle: 'Rain (3)' }])
  })

  it('does not let a binned Name (1) consume the counter', () => {
    const renames = planBinRestoreRenames({
      restored,
      conversations: [
        restored,
        { id: 'existing', title: 'Rain', kind: 'video' },
        { id: 'binned-counter', title: 'Rain (1)', kind: 'video' },
      ],
      binnedIds: ['restored', 'binned-counter'],
      memberships: {},
      libraries,
    })
    expect(renames).toEqual([{ id: 'existing', fromTitle: 'Rain', toTitle: 'Rain (1)' }])
  })

  it('renames nothing when the same name is in a different library', () => {
    const renames = planBinRestoreRenames({
      restored,
      conversations: [restored, { id: 'existing', title: 'Rain', kind: 'video' }],
      binnedIds: ['restored'],
      memberships: { restored: 'lib1', existing: 'lib2' },
      libraries,
    })
    expect(renames).toEqual([])
  })

  it('renames nothing with no collision, or when the match is chat/storyboard/binned', () => {
    const base = { restored, binnedIds: ['restored', 'binned-match'], memberships: {}, libraries, storyboardIds: ['board'] }
    expect(planBinRestoreRenames({ ...base, conversations: [restored, { id: 'other', title: 'Cloud', kind: 'video' }] })).toEqual([])
    expect(planBinRestoreRenames({ ...base, conversations: [
      restored,
      { id: 'chat-match', title: 'Rain', kind: 'chat' },
      { id: 'board', title: 'Rain', kind: 'video' },
      { id: 'binned-match', title: 'Rain', kind: 'video' },
    ] })).toEqual([])
  })

  it('treats a stale library membership as Recent on both sides', () => {
    const renames = planBinRestoreRenames({
      restored,
      conversations: [restored, { id: 'existing', title: 'Rain', kind: 'video' }],
      binnedIds: ['restored'],
      memberships: { restored: 'deleted-lib', existing: 'also-deleted' },
      libraries,
    })
    expect(renames).toEqual([{ id: 'existing', fromTitle: 'Rain', toTitle: 'Rain (1)' }])
  })
})
