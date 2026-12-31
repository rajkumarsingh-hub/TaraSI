// Pure cast-mapping helpers extracted from NewVideoPage.tsx (monolith
// burn-down, item 2/5): matching story-plan roles to saved characters and
// rewriting plan/prompt text with the mapped names. No React, no I/O.

export type Character = {
  id: string
  name: string
  description: string
  reference_images?: string[]
  generated_media_id?: string
  character_image_id?: string
  dialogue_style?: string
  storyboard_style?: string
  video_specs?: { aspect_ratio?: string; frame_rate?: string | number; resolution?: string; style?: string }
}
export type Dialogue = { time_seconds: number; speaker: string; text: string; delivery?: string }
export type Shot = {
  id: string
  start_seconds: number
  end_seconds: number
  scene_title: string
  characters: string[]
  action: string
  staging: string
  camera: string
  lighting: string
  dialogue: Dialogue[]
}
export type StoryPlan = {
  duration_seconds: number
  duration_rationale?: string
  planner_model?: string
  planner_seconds?: number
  quality_issues?: string[]
  soundscape?: Array<{ sound: string; start_seconds: number; end_seconds: number; level: string }>
  characters: Array<{ name: string; visual_identity: string; dialogue_style?: string }>
  scenes: Array<{ id: string; title: string; start_seconds: number; end_seconds: number; shot_ids: string[] }>
  shots: Shot[]
  dialogues: Dialogue[]
}
export type CharacterMapping = Record<string, string | null>

// Match names as whole words and replace in one pass so two characters can swap names.
export function replaceCastText(text: string, replacements: Array<[string, string]>) {
  const entries = replacements.filter(([from, to]) => from && from !== to)
    .sort((a, b) => b[0].length - a[0].length)
  if (!entries.length) return text
  const escape = (value: string) => value.replace(/[.*+?^${}()|[\]\\]/g, '\\$&')
  const lookup = new Map(entries.map(([from, to]) => [from.toLowerCase(), to]))
  const pattern = new RegExp('(?<![\\p{L}\\p{N}_])(?:' + entries.map(([from]) => escape(from)).join('|') + ')(?![\\p{L}\\p{N}_])', 'giu')
  return text.replace(pattern, match => lookup.get(match.toLowerCase()) ?? match)
}

export function autoMapCast(story: StoryPlan, selected: Character[]): CharacterMapping {
  const mapping: CharacterMapping = Object.fromEntries(story.characters.map(role => [role.name, null]))
  const remaining = new Set(selected.map(character => character.id))
  // A sole selected gallery character is authoritative for a sole story
  // role, even when the brief/planner named that role differently. This
  // is what lets the user switch the gallery character for a story.
  if (story.characters.length === 1 && selected.length === 1) {
    mapping[story.characters[0].name] = selected[0].id
    return mapping
  }
  const stop = new Set(['the','and','with','from','that','this','character','wears','wearing','keep','same','every','shot','scene','voice','style'])
  const words = (text: string) => new Set((text.toLowerCase().match(/[a-z]{3,}/g) || []).filter(word => !stop.has(word)))
  const pairs = story.characters.flatMap((role, index) => selected.map((character, order) => {
    const a = words(role.visual_identity + ' ' + (role.dialogue_style || ''))
    const b = words(character.description + ' ' + (character.dialogue_style || ''))
    const overlap = [...a].filter(word => b.has(word)).length
    const exact = role.name.toLowerCase() === character.name.toLowerCase()
    return { role: role.name, id: character.id, index, order, exact, overlap, score: (exact ? 1000 : 0) + overlap }
  })).sort((a, b) => b.score - a.score || a.index - b.index || a.order - b.order)
  for (const pair of pairs) {
    // Never greedily assign an unrelated gallery character to a role:
    // exact name or a real identity overlap only. Anything else stays
    // unmapped for the user to choose in the mapping picker.
    if ((pair.exact || pair.overlap > 0) && !mapping[pair.role] && remaining.has(pair.id)) {
      mapping[pair.role] = pair.id
      remaining.delete(pair.id)
    }
  }
  return mapping
}

export function castReplacements(story: StoryPlan, mapping: CharacterMapping, library: Character[], identities = false): Array<[string, string]> {
  return story.characters.flatMap(role => {
    const character = library.find(item => item.id === mapping[role.name])
    if (!character) return []
    const pairs: Array<[string, string]> = [[role.name, character.name]]
    if (identities) {
      pairs.push([role.visual_identity, character.description])
      if (role.dialogue_style && character.dialogue_style) pairs.push([role.dialogue_style, character.dialogue_style])
    }
    return pairs
  })
}

export function mappedStory(story: StoryPlan, mapping: CharacterMapping, library: Character[]): StoryPlan {
  const replacements = castReplacements(story, mapping, library)
  const visit = (value: unknown, key = ''): unknown => {
    if (typeof value === 'string') return /(^id$|_id$|_ids$)/.test(key) ? value : replaceCastText(value, replacements)
    if (Array.isArray(value)) return value.map(item => visit(item, key))
    if (value && typeof value === 'object') return Object.fromEntries(Object.entries(value).map(([k, v]) => [k, visit(v, k)]))
    return value
  }
  const result = visit(story) as StoryPlan
  result.characters = story.characters.map((role, index) => {
    const character = library.find(item => item.id === mapping[role.name])
    return character ? { ...result.characters[index], name: character.name, visual_identity: character.description,
      dialogue_style: character.dialogue_style || role.dialogue_style } : result.characters[index]
  })
  return result
}

export const castLocksMarker = 'AUTHORITATIVE CONFIGURED CHARACTER LOCKS'

// Keep at most one locks block: the backend render, cast mapping and
// saved prompts can each append one, and the generator must see the
// character locks exactly once.
export function dedupeCharacterLocks(text: string): string {
  const marker = /^[^\n]*(?:CHARACTER LOCKS|AUTHORITATIVE CONFIGURED CHARACTER LOCKS)[^\n]*$/gm
  const matches = [...text.matchAll(marker)]
  if (!matches.length) return text
  const head = text.slice(0, matches[0].index).trimEnd()
  const seen = new Set<string>()
  const lines: string[] = []
  for (const match of matches) {
    const start = (match.index ?? 0) + match[0].length
    const rest = text.slice(start)
    const end = rest.indexOf('\n\n')
    const block = end === -1 ? rest : rest.slice(0, end)
    for (const line of block.split('\n')) {
      const key = line.trim().toLowerCase()
      if (key && !seen.has(key)) { seen.add(key); lines.push(line) }
    }
  }
  const last = matches[matches.length - 1]
  const tailStart = (last.index ?? 0) + last[0].length
  const tailRest = text.slice(tailStart)
  const tailEnd = tailRest.indexOf('\n\n')
  const tail = tailEnd === -1 ? '' : tailRest.slice(tailEnd).trim()
  const locks = lines.length ? '\n\nCHARACTER LOCKS:\n' + lines.join('\n') : ''
  return head + locks + (tail ? '\n\n' + tail : '')
}

export function mappedCastPrompt(text: string, story: StoryPlan, mapping: CharacterMapping, library: Character[]) {
  const main = text.split(castLocksMarker)[0].trimEnd()
  const mapped = replaceCastText(main, castReplacements(story, mapping, library, true))
  const cast = [...new Map(story.characters
    .map(role => library.find(item => item.id === mapping[role.name]))
    .filter((item): item is Character => Boolean(item))
    .map(character => [character.id, character])).values()]
  if (!cast.length) return dedupeCharacterLocks(mapped)
  // The rendered prompt already carries each identity once in the
  // CHARACTER BIBLE and voice locks in CHARACTER LOCKS; appending the
  // full descriptions again only duplicated them.
  if (mapped.includes('CHARACTER BIBLE')) return dedupeCharacterLocks(mapped)
  return dedupeCharacterLocks(mapped + '\n\n' + castLocksMarker + ' — preserve these designs exactly:\n' + cast.map(character =>
    '- ' + character.name + ': ' + character.description + (character.dialogue_style ? '\n  Dialogue style: ' + character.dialogue_style : '')).join('\n'))
}


export type GenderCue = 'female' | 'male' | null
export function genderCue(text: string): GenderCue {
  const t = ` ${String(text || '').toLowerCase()} `
  const female = /\b(female|woman|women|girl|girls|lady|mother|mom|sister|daughter|wife|she|her|hers|actress|heroine|queen|princess)\b/.test(t)
  const male = /\b(male|man|men|boy|boys|father|dad|brother|son|husband|he|him|his|actor|hero|king|prince)\b/.test(t)
  if (female === male) return null
  return female ? 'female' : 'male'
}
export function characterGender(character: Character): GenderCue {
  return genderCue(`${character.name} ${character.description || ''} ${character.dialogue_style || ''}`)
}
// A female story must not silently use a male gallery character (or the
// reverse): report the mismatch and the matching gallery character.
export function genderMismatch(brief: string, selected: Character[], all: Character[]) {
  const wanted = genderCue(brief)
  if (!wanted || selected.length !== 1) return null
  const chosen = characterGender(selected[0])
  if (!chosen || chosen === wanted) return null
  const suggestion = all.find(c => c.id !== selected[0].id && characterGender(c) === wanted) || null
  return { wanted, chosen, selected: selected[0], suggestion }
}
