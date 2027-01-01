// Still-image narration styles: the video is a sequence of still images
// (comic panels, line art, explainer illustrations) with a narrator voice
// and a slow zoom/parallax move per scene. There is no character animation,
// so narration is always on and lip-sync/singing never apply.
export const stillNarrationStyles = ['comic_book', 'line_art', 'animated_explainer', 'stick_figure'] as const

export const stickCastModes = [
  ['single', 'One stick figure character'],
  ['multiple', 'Multiple stick figure characters'],
] as const
export type StickCastMode = typeof stickCastModes[number][0]
export function readStickCastMode(value: unknown): StickCastMode {
  return value === 'multiple' ? 'multiple' : 'single'
}
export function isStickFigureStyle(style: string): boolean { return style === 'stick_figure' }

export function isStillNarrationStyle(style: string): boolean {
  return (stillNarrationStyles as readonly string[]).includes(style)
}

// Voice performances that make sense for a narrator over stills. Singing
// styles (song/chant/rap) and character speech/dialogue are excluded.
export const stillNarrationVoiceStyles = ['auto', 'narration', 'story', 'poetry', 'rhyme'] as const

export function effectiveVoiceStyle<T extends string>(style: string, voiceStyle: T): T | 'narration' {
  if (!isStillNarrationStyle(style)) return voiceStyle
  return (stillNarrationVoiceStyles as readonly string[]).includes(voiceStyle) ? voiceStyle : 'narration'
}

// Audio flags actually sent to the backend. In still-narration mode these
// are forced regardless of any stale checkbox/voice state left over from
// another style.
export function effectiveAudioOptions<T extends string>(
  style: string,
  options: { narration: boolean; lipSynced: boolean; voiceStyle: T },
): { narration: boolean; lip_synced: boolean; voice_style: T | 'narration' } {
  const still = isStillNarrationStyle(style)
  return {
    narration: still ? true : options.narration,
    lip_synced: still ? false : options.lipSynced,
    voice_style: effectiveVoiceStyle(style, options.voiceStyle),
  }
}

export const zoomDirections = [
  ['alternate', 'Alternate zoom in/out'],
  ['zoom_in', 'Zoom in'],
  ['zoom_out', 'Zoom out'],
] as const
export type ZoomDirection = typeof zoomDirections[number][0]

export function readZoomDirection(value: unknown): ZoomDirection {
  return zoomDirections.find(([id]) => id === value)?.[0] || 'alternate'
}

export const stickPalettes = [
  ['black_white', 'Black & white (tile doodle)'],
  ['colour', 'Colour doodle'],
  ['sepia', 'Sepia'],
  ['pastel', 'Pastel'],
  ['night', 'Night'],
] as const
export type StickPalette = typeof stickPalettes[number][0]
export function readStickPalette(value: unknown): StickPalette {
  return stickPalettes.find(([id]) => id === value)?.[0] || 'black_white'
}

// Narration voice presets. Raj approved deep narrator as default
// on 2026-12-31 after hearing channel-voice clarity samples.
export const voicePresets = [
  ['', 'Auto / character voice'],
  ['deep_narrator', 'Deep narrator (Kahaniyon style)'],
  ['energetic_hindi', 'Energetic Hindi (ApneKaamKaAI style)'],
] as const
export type VoicePreset = typeof voicePresets[number][0]
export function readVoicePreset(value: unknown): VoicePreset {
  return voicePresets.find(([id]) => id === value)?.[0] || 'deep_narrator'
}
export const stickRenderModes = [
  ['growth', 'Drawn to Growth glow — dark stage, HUD counters, camera shots, score (9:16 Shorts)'],
  ['doodle', '2D tile doodle'],
  ['depth', '3D cinematic depth — bean character in a 3D set, colour'],
  ['depth3d', 'Real 3D set (three.js) — camera, depth of field, shadows'],
] as const
export type StickRenderMode = typeof stickRenderModes[number][0]
export function readStickRenderMode(value: unknown): StickRenderMode {
  return value === 'growth' ? 'growth' : value === 'depth3d' ? 'depth3d' : value === 'depth' ? 'depth' : 'doodle'
}

export const stickCaptionFormats = [
  ['narration', 'Narration + captions (deep narrator voice)'],
  ['captions_only', 'Captions + music only (wordless)'],
  ['music_only', 'Music only (no voice, no captions)'],
] as const
export type StickCaptionFormat = typeof stickCaptionFormats[number][0]
export function readStickCaptionFormat(value: unknown): StickCaptionFormat {
  return stickCaptionFormats.find(([id]) => id === value)?.[0] || 'narration'
}
