import { useEffect, useState } from 'react'

type Character = { name: string; visual_identity: string; dialogue_style?: string }
type Dialogue = { time_seconds: number; speaker: string; text: string; delivery?: string }
type Shot = {
  start_seconds: number
  end_seconds: number
  scene_title: string
  action: string
  staging: string
  characters: string[]
  camera: string
  lighting: string
  dialogue: Dialogue[]
}
type StoryPlan = { characters?: Character[]; shots?: Shot[] } | null

function useStoryPlan(mount: HTMLElement) {
  const [plan, setPlan] = useState<StoryPlan>(() => {
    try { return JSON.parse(mount.dataset.storyPlan || 'null') as StoryPlan } catch { return null }
  })
  useEffect(() => {
    const update = (event: Event) => {
      const detail = (event as CustomEvent<{ plan?: StoryPlan }>).detail
      setPlan(detail?.plan || null)
    }
    mount.ownerDocument.addEventListener('tara:video-story-plan', update)
    return () => mount.ownerDocument.removeEventListener('tara:video-story-plan', update)
  }, [mount])
  return plan
}

export function VideoStoryCharacters({ mount }: { mount: HTMLElement }) {
  const plan = useStoryPlan(mount)
  return <>{(plan?.characters || []).map((character, index) => <li key={`${character.name}-${index}`}>
    <strong>{character.name}</strong><span> — {character.visual_identity}</span>
    {character.dialogue_style && <p>Dialogue style: {character.dialogue_style}</p>}
  </li>)}</>
}

export function VideoStoryShots({ mount }: { mount: HTMLElement }) {
  const plan = useStoryPlan(mount)
  return <>{(plan?.shots || []).map((shot, index) => <li key={`${shot.start_seconds}-${index}`}>
    <strong>{Number(shot.start_seconds).toFixed(2)}–{Number(shot.end_seconds).toFixed(2)}s · {shot.scene_title}</strong>
    <p>{shot.action}</p>
    <p>Staging: {shot.staging}</p>
    <small>Characters: {(shot.characters || []).join(', ') || 'none'} · Camera: {shot.camera} · Lighting: {shot.lighting}</small>
    {(shot.dialogue || []).map((line, lineIndex) => <p key={`${line.time_seconds}-${lineIndex}`}>
      {Number(line.time_seconds).toFixed(2)}s {line.speaker}: “{line.text}”{line.delivery ? ` (${line.delivery})` : ''}
    </p>)}
  </li>)}</>
}

export function VideoStoryPlanNote({ mount }: { mount: HTMLElement }) {
  const plan = useStoryPlan(mount)
  const promptMount = mount.ownerDocument.getElementById('videoPromptPreviewMount')
  const [prompt, setPrompt] = useState(promptMount?.dataset.value || '')
  useEffect(() => {
    if (!promptMount) return
    const update = (event: Event) => {
      const value = (event as CustomEvent<{ value?: string }>).detail?.value
      if (typeof value === 'string') setPrompt(value)
    }
    promptMount.addEventListener('tara:video-prompt-preview-value', update)
    return () => promptMount.removeEventListener('tara:video-prompt-preview-value', update)
  }, [promptMount])
  const note = !plan ? '' : prompt === (mount.dataset.originalPrompt || '')
    ? 'Saved separately as scenes, timed shots, character references, and dialogue records.'
    : 'The generation prompt has manual edits; the structured storyboard below remains Tara’s original generated plan.'
  return <>{note}</>
}

export function VideoStoryPlanContent({ mount }: { mount: HTMLElement }) {
  const plan = useStoryPlan(mount)
  return <>
    <h2 className="video-section-title">Review Tara's story plan</h2>
    <p className="video-section-subtitle">Tara generated a character bible, a timed shot timeline, dialogue, and the video generation prompt. Review and edit the whole plan before saving it as a draft.</p>
    <details className="storyboard-details">
      <summary>Structured storyboard</summary>
      <h3>Character bible</h3>
      <ul>{(plan?.characters || []).map((character, index) => <li key={`${character.name}-${index}`}>
        <strong>{character.name}</strong><span> — {character.visual_identity}</span>
        {character.dialogue_style && <p>Dialogue style: {character.dialogue_style}</p>}
      </li>)}</ul>
      <h3>Timed shots and dialogue</h3>
      <ol>{(plan?.shots || []).map((shot, index) => <li key={`${shot.start_seconds}-${index}`}>
        <strong>{Number(shot.start_seconds).toFixed(2)}–{Number(shot.end_seconds).toFixed(2)}s · {shot.scene_title}</strong>
        <p>{shot.action}</p><p>Staging: {shot.staging}</p>
        <small>Characters: {(shot.characters || []).join(', ') || 'none'} · Camera: {shot.camera} · Lighting: {shot.lighting}</small>
        {(shot.dialogue || []).map((line, lineIndex) => <p key={`${line.time_seconds}-${lineIndex}`}>
          {Number(line.time_seconds).toFixed(2)}s {line.speaker}: “{line.text}”{line.delivery ? ` (${line.delivery})` : ''}
        </p>)}
      </li>)}</ol>
      <small><VideoStoryPlanNote mount={mount} /></small>
    </details>
  </>
}
