import { act, cleanup, render, screen } from '@testing-library/react'
import { afterEach, describe, expect, it, vi } from 'vitest'

vi.mock('../../src/MediaThumbnail', () => ({ default: ({ alt }: { alt: string }) => <img alt={alt} /> }))
vi.mock('../../src/MediaVideoPlayer', () => ({ default: ({ label }: { label: string }) => <video aria-label={label} controls /> }))
vi.mock('../../src/VideoGenerationPipeline', () => ({ default: () => null }))
vi.mock('../../src/ImageGenerationPipeline', () => ({ default: () => null }))
vi.mock('../../src/CharacterVisualStylePicker', () => ({
  default: () => null,
  characterVisualStyle: () => 'Cinematic',
}))

import { VideoCharacterDetails } from '../../src/VideoCharacterScreens'

afterEach(() => cleanup())

function show(character: Record<string, unknown>) {
  const mount = document.createElement('div')
  document.body.appendChild(mount)
  render(<VideoCharacterDetails mount={mount} />)
  act(() => {
    mount.dispatchEvent(new CustomEvent('tara:video-character-display', { detail: { character } }))
  })
  return mount
}

const base = {
  id: 'aryan', name: 'Aryan', description: 'A curious boy', voice_name: 'Junior',
  voice_language: 'en-IN', voice_profile: { age_years: 11, gender: 'male', language: 'en-IN' },
  character_image_id: 'img-1', video_specs: { aspect_ratio: '9:16', resolution: '576p' },
  video_guidance: 'Dialogue: Hello friends!',
}

describe('character profile top section', () => {
  it('shows image, summary chips and an empty video state with generate action', () => {
    show(base)
    expect(screen.getByAltText('Aryan generated portrait')).toBeTruthy()
    expect(screen.getByText('11 years')).toBeTruthy()
    expect(screen.getByText('No character video yet')).toBeTruthy()
    expect(screen.getByRole('button', { name: 'Generate video' })).toBeTruthy()
    expect(screen.getByText('Voice: Junior')).toBeTruthy()
  })

  it('shows the generated video on the right with regenerate and download', () => {
    show({ ...base, generated_media_id: 'vid-1' })
    expect(screen.getByLabelText('Aryan generated video')).toBeTruthy()
    expect(screen.getByRole('button', { name: 'Regenerate video' })).toBeTruthy()
    expect(screen.getByRole('link', { name: 'Download' })).toBeTruthy()
    expect(screen.getByText('Video ready')).toBeTruthy()
  })
})
