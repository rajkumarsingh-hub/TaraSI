import { describe, expect, it } from 'vitest'
import { emptyIdentity, identityBrief, resolveIdentity } from '../../src/characterIdentity'
import { autoMapCast, mappedCastPrompt, mappedStory, type Character, type StoryPlan } from '../../src/videoCastMapping'

// Synthetic gallery fixtures only.
const asha: Character = { id: 'synthetic-a', name: 'Synthetic Asha', description: 'Synthetic Asha, seven years old, teal dress, yellow shoes.', dialogue_style: 'bright synthetic voice' }
const bruno: Character = { id: 'synthetic-b', name: 'Synthetic Bruno', description: 'Synthetic Bruno, ten years old, green jacket, brown boots.', dialogue_style: 'calm synthetic voice' }
const story = (names: string[]): StoryPlan => ({
  duration_seconds: 10,
  characters: names.map(name => ({ name, visual_identity: `${name} planner identity`, dialogue_style: 'planner voice' })),
  scenes: [{ id: 's1', title: 'Courtyard', start_seconds: 0, end_seconds: 10, shot_ids: ['shot-1'] }],
  shots: [{ id: 'shot-1', start_seconds: 0, end_seconds: 10, scene_title: 'Courtyard', characters: names, action: `${names[0]} waters a plant.`, staging: '', camera: '', lighting: '', dialogue: names.map(name => ({ time_seconds: 1, speaker: name, text: 'Hello.' })) }],
  dialogues: names.map(name => ({ time_seconds: 1, speaker: name, text: 'Hello.' })),
})

describe('comic gallery character selection (synthetic)', () => {
  it('blank identity fields never inherit another character', () => {
    const resolved = resolveIdentity(emptyIdentity())
    expect(Object.values(resolved).every(value => value === '')).toBe(true)
    expect(identityBrief(emptyIdentity())).toBe('')
    const partial = { ...emptyIdentity(), name: 'Synthetic Asha', clothing: 'Teal dress' }
    expect(identityBrief(partial)).toBe('Clothing and graphics: Teal dress')
    expect(identityBrief(partial)).not.toMatch(/Krish|ENJOY|toddler|navy/i)
  })

  it('sole selected character recasts a differently named story role', () => {
    const plan = story(['OldRole'])
    expect(autoMapCast(plan, [asha])).toEqual({ OldRole: 'synthetic-a' })
    expect(autoMapCast(plan, [bruno])).toEqual({ OldRole: 'synthetic-b' })
    const mappedA = mappedStory(plan, { OldRole: asha.id }, [asha, bruno])
    const mappedB = mappedStory(plan, { OldRole: bruno.id }, [asha, bruno])
    expect(mappedA.characters[0].name).toBe('Synthetic Asha')
    expect(mappedA.characters[0].visual_identity).toContain('teal dress')
    expect(mappedA.shots[0].action).toContain('Synthetic Asha waters')
    expect(mappedA.dialogues[0].speaker).toBe('Synthetic Asha')
    expect(mappedB.characters[0].name).toBe('Synthetic Bruno')
    expect(mappedB.characters[0].visual_identity).toContain('green jacket')
    expect(JSON.stringify(mappedB)).not.toContain('Synthetic Asha')
    expect(mappedCastPrompt('OldRole waters a plant.', plan, { OldRole: bruno.id }, [asha, bruno]))
      .toContain('Synthetic Bruno')
  })

  it('multiple characters map by exact name and stay distinct', () => {
    const plan = story(['Synthetic Bruno', 'Synthetic Asha'])
    expect(autoMapCast(plan, [asha, bruno])).toEqual({
      'Synthetic Bruno': 'synthetic-b', 'Synthetic Asha': 'synthetic-a',
    })
  })

  it('unrelated roles are not greedily assigned a gallery character', () => {
    const plan = story(['Role One', 'Role Two'])
    plan.characters[0].visual_identity = 'purple robot with antennae'
    plan.characters[1].visual_identity = 'silver statue with wings'
    expect(autoMapCast(plan, [asha, bruno])).toEqual({ 'Role One': null, 'Role Two': null })
  })
})
