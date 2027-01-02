import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react'
import { afterEach, describe, expect, it, vi } from 'vitest'

vi.mock('@tauri-apps/api/core', () => ({ invoke: vi.fn(async () => ({})) }))
vi.mock('@tauri-apps/api/event', () => ({ listen: vi.fn(async () => () => {}) }))

import CharacterVisualStylePicker, { characterVisualStyle } from '../../src/CharacterVisualStylePicker'
import NewVideoPage from '../../src/NewVideoPage'
import SceneProductionProgress from '../../src/SceneProductionProgress'
import VideoGenerationPipeline from '../../src/VideoGenerationPipeline'
import { effectiveAudioOptions, isStillNarrationStyle, readStickRenderMode, readStickCaptionFormat, readVoicePreset, readZoomDirection } from '../../src/stillNarration'
import { genderMismatch } from '../../src/videoCastMapping'

afterEach(() => { cleanup(); document.body.replaceChildren(); vi.unstubAllGlobals() })

describe('comic character visual style', () => {
  it('maps comic aliases from storyboard_style and video_specs', () => {
    expect(characterVisualStyle({ storyboard_style: 'comic' })).toBe('comic')
    expect(characterVisualStyle({ storyboard_style: 'comic_book' })).toBe('comic')
    expect(characterVisualStyle({ video_specs: { style: 'comic_book' } })).toBe('comic')
    expect(characterVisualStyle({ video_specs: { style: 'comic' } })).toBe('comic')
    // Existing styles are unchanged.
    expect(characterVisualStyle({ storyboard_style: 'cartoon' })).toBe('cartoon')
    expect(characterVisualStyle({})).toBe('cinematic')
  })

  it('offers Comic in the picker and reports selection', () => {
    const onChange = vi.fn()
    render(<CharacterVisualStylePicker value="comic" onChange={onChange} />)
    const comic = screen.getByRole('button', { name: 'Select Comic' })
    expect(comic.getAttribute('aria-pressed')).toBe('true')
    fireEvent.click(screen.getByRole('button', { name: 'Select Cartoon' }))
    expect(onChange).toHaveBeenCalledWith('cartoon')
  })
})

describe('still-narration audio rules', () => {
  it('forces narration on, lip-sync off and a narration voice in still styles', () => {
    for (const style of ['comic_book', 'line_art', 'animated_explainer']) {
      expect(isStillNarrationStyle(style)).toBe(true)
      expect(effectiveAudioOptions(style, { narration: false, lipSynced: true, voiceStyle: 'song' }))
        .toEqual({ narration: true, lip_synced: false, voice_style: 'narration' })
      expect(effectiveAudioOptions(style, { narration: false, lipSynced: true, voiceStyle: 'rhyme' }).voice_style)
        .toBe('rhyme')
    }
  })

  it('leaves animated styles untouched and defaults zoom to alternate', () => {
    expect(isStillNarrationStyle('cinematic_stylized_3d')).toBe(false)
    expect(effectiveAudioOptions('cinematic_stylized_3d', { narration: false, lipSynced: true, voiceStyle: 'song' }))
      .toEqual({ narration: false, lip_synced: true, voice_style: 'song' })
    expect(readZoomDirection(undefined)).toBe('alternate')
    expect(readZoomDirection('zoom_in')).toBe('zoom_in')
    expect(readZoomDirection('sideways')).toBe('alternate')
  })
})

describe('still-narration pipeline rendering', () => {
  const stillSteps = [
    { id: 'planning', label: 'Plan Story', status: 'complete' as const },
    { id: 'narration_script', label: 'Write Narration Script', status: 'complete' as const },
    { id: 'images', label: 'Comic Scene Images', status: 'active' as const },
    { id: 'zoom', label: 'Zoom and Pan Stills', status: 'waiting' as const },
    { id: 'sound', label: 'Mix Narration', status: 'waiting' as const },
    { id: 'export', label: 'Save to Library', status: 'waiting' as const },
  ]

  it('renders backend still stages as-is with no Load Video Model or LipDub', () => {
    render(<VideoGenerationPipeline progress="Working" progressPercent={40} steps={stillSteps} running />)
    expect(screen.getByText('Write Narration Script')).toBeTruthy()
    expect(screen.getByText(/Zoom and Pan Stills/)).toBeTruthy()
    expect(screen.queryByText(/Load Video Model/)).toBeNull()
    expect(screen.queryByText(/LipDub/)).toBeNull()
    expect(screen.queryByText(/Animate Scenes/)).toBeNull()
  })

  it('scene production progress keeps backend labels for new stage ids', () => {
    render(<SceneProductionProgress pipeline={{
      stage: 'images', message: 'Drawing scenes', total: 3, images: 1, animations: 0,
      steps: stillSteps.map(step => ({ ...step, count: step.id === 'images' ? 1 : null, total: step.id === 'images' ? 3 : null })),
    }} />)
    expect(screen.getByText('Write Narration Script')).toBeTruthy()
    expect(screen.getByText(/Zoom and Pan Stills/)).toBeTruthy()
    expect(screen.queryByText(/Load Video Model/)).toBeNull()
    expect(screen.queryByText(/LipDub/)).toBeNull()
  })
})

describe('New Video still-narration controls and payloads', () => {
  it('comic book forces narration, disables lip-sync, restricts voices and sends zoom_direction', async () => {
    const bodies: Record<string, Record<string, unknown>> = {}
    const reply = (value: unknown) => ({
      ok: true, status: 200, statusText: 'OK',
      text: async () => JSON.stringify(value), json: async () => value,
    })
    vi.stubGlobal('fetch', vi.fn(async (url: string, init?: { body?: string }) => {
      if (init?.body) bodies[url] = JSON.parse(init.body)
      if (url === '/api/video/characters') return reply({ characters: [] })
      if (url === '/api/video/languages') return reply({ supported_languages: ['en'], default_language: 'en' })
      if (url === '/api/conversations') return reply({ conversation: { id: 'conv-1', title: 'Comic story' } })
      if (url === '/api/video/story-plan') return reply({
        prompt: 'Comic prompt',
        story_plan: {
          duration_seconds: 15, duration_rationale: 'Fits the narration.',
          characters: [], scenes: [], shots: [], dialogues: [], soundscape: [],
        },
      })
      if (url === '/api/video/projects') return reply({ project: { id: 'p1', title: 'Comic story' }, projects: [] })
      if (url === '/api/video/projects/activity') return reply({ active: false, phase: 'idle', scene_pipeline: null })
      return reply({})
    }))
    const mount = document.createElement('div')
    document.body.append(mount)
    render(<NewVideoPage mount={mount} />)

    // Start from stale animated-style state: lip-sync on, narration off, song voice.
    const voice = await screen.findByLabelText('Voice performance') as HTMLSelectElement
    fireEvent.change(voice, { target: { value: 'song' } })
    expect((screen.getByLabelText('Lip-sync') as HTMLInputElement).checked).toBe(true)
    expect((screen.getByLabelText('Narration') as HTMLInputElement).checked).toBe(false)
    expect(screen.queryByLabelText('Zoom direction')).toBeNull()

    fireEvent.click(screen.getByRole('button', { name: 'Select Comic book' }))

    const lipSync = screen.getByLabelText('Lip-sync') as HTMLInputElement
    const narration = screen.getByLabelText('Narration') as HTMLInputElement
    expect(lipSync.checked).toBe(false)
    expect(lipSync.disabled).toBe(true)
    expect(narration.checked).toBe(true)
    expect(narration.disabled).toBe(true)
    expect(screen.getByText(/Comic book stills use narration — no lip-sync needed/)).toBeTruthy()

    const stillVoice = screen.getByLabelText('Voice performance') as HTMLSelectElement
    expect(stillVoice.value).toBe('narration')
    expect([...stillVoice.options].map(option => option.value))
      .toEqual(['auto', 'narration', 'story', 'poetry', 'rhyme'])

    const zoom = screen.getByLabelText('Zoom direction') as HTMLSelectElement
    expect(zoom.value).toBe('alternate')
    expect([...zoom.options].map(option => option.textContent))
      .toEqual(['Alternate zoom in/out', 'Zoom in', 'Zoom out'])
    fireEvent.change(zoom, { target: { value: 'zoom_in' } })

    fireEvent.change(screen.getByLabelText(/Topic or brief/), { target: { value: 'A short comic story about a lost key.' } })
    fireEvent.click(screen.getByRole('button', { name: /Generate prompt/ }))

    await waitFor(() => expect(bodies['/api/video/projects']).toBeTruthy())
    for (const url of ['/api/video/story-plan', '/api/video/projects']) {
      expect(bodies[url]).toMatchObject({
        visual_style: 'comic_book', narration: true, lip_synced: false,
        voice_style: 'narration', zoom_direction: 'zoom_in',
      })
    }
  })
})

describe('stick depth, captions and voice presets', () => {
  it('normalises render mode and voice preset with no silent default', () => {
    expect(readStickRenderMode('growth')).toBe('2_5d')
    expect(readStickRenderMode('depth')).toBe('2_5d')
    expect(readStickRenderMode('2d')).toBe('2d')
    expect(readStickRenderMode('2_5d')).toBe('2_5d')
    expect(readStickCaptionFormat('captions_only')).toBe('captions_only')
    expect(readStickCaptionFormat('music_only')).toBe('music_only')
    expect(readStickCaptionFormat('bogus')).toBe('narration')
    expect(readStickRenderMode('bogus')).toBe('2_5d')
    expect(readVoicePreset('deep_narrator')).toBe('deep_narrator')
    expect(readVoicePreset('energetic_hindi')).toBe('energetic_hindi')
    expect(readVoicePreset(undefined)).toBe('deep_narrator')
    expect(readVoicePreset('bogus')).toBe('deep_narrator')
  })

  it('female comic story suggests the matching gallery character', () => {
    const krish = { id: 'k', name: 'Krish', description: 'A young man, he wears a blue shirt' }
    const navya = { id: 'n', name: 'Navya', description: 'A young woman, she wears a red dress' }
    const mismatch = genderMismatch(
      'A girl finds a lost key and she runs home', [krish], [krish, navya])
    expect(mismatch?.wanted).toBe('female')
    expect(mismatch?.suggestion?.name).toBe('Navya')
    expect(genderMismatch('A girl finds a lost key', [navya], [krish, navya])).toBeNull()
  })

  it('scene progress shows elapsed, ETA and preflight estimate', () => {
    render(<SceneProductionProgress pipeline={{
      stage: 'animations', message: 'Render Stick Animation', total: 7,
      images: 0, animations: 2, elapsed_seconds: 42, eta_seconds: 18,
      preflight: { scenes: 7, frames: 720, estimated_seconds: 60, warnings: [] },
      steps: [
        { id: 'voice', label: 'Prepare Voice', status: 'complete' },
        { id: 'timing', label: 'Measure Narration', status: 'complete' },
        { id: 'animations', label: 'Render Stick Animation', status: 'active', progress: 0.3 },
        { id: 'export', label: 'Save to Library', status: 'waiting' },
      ],
    }} />)
    expect(screen.getByText(/42s elapsed/)).toBeTruthy()
    expect(screen.getByText(/~18s left/)).toBeTruthy()
    expect(screen.getByText(/preflight ~60s render/)).toBeTruthy()
    expect(screen.queryByText(/Load video model/i)).toBeNull()
    expect(screen.queryByText(/character voice/i)).toBeNull()
  })
})
