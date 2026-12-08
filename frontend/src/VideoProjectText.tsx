type TransitionReview = {
  frame?: number
  score?: number | null
  character_score?: number | null
  background_score?: number | null
  prompt_match_score?: number | null
  evidence?: string
}

type IterationReview = {
  assembled?: boolean
  iteration?: number
  score?: number | null
  candidate_score?: number | null
  prompt_match_score?: number | null
  candidate_prompt_match_score?: number | null
  transition_scores?: TransitionReview[]
}

export default function VideoProjectText({ mount }: { mount: HTMLElement }) {
  let reviews: IterationReview[] = []
  try {
    const parsed = JSON.parse(mount.dataset.reviews || '[]')
    if (Array.isArray(parsed)) reviews = parsed
  } catch { /* Invalid review data should not break the project list. */ }

  const text = reviews.map((review) => {
    const label = review.assembled ? `Retake ${review.iteration} assembled` : review.iteration === 0 ? 'Initial render' : `Retake ${review.iteration} candidate`
    const lines = [`${label}: continuity ${review.score ?? review.candidate_score ?? '—'}/100; prompt match ${review.prompt_match_score ?? review.candidate_prompt_match_score ?? '—'}% (required 98%)`]
    for (const transition of review.transition_scores || []) {
      lines.push(`  Frames ${transition.frame}–${Number(transition.frame) + 1}: continuity ${transition.score ?? '—'}, character ${transition.character_score ?? '—'}, background ${transition.background_score ?? '—'}, prompt match ${transition.prompt_match_score ?? '—'}%${transition.evidence ? ` — ${transition.evidence}` : ''}`)
    }
    return lines.join('\n')
  }).join('\n\n')

  return <details>
    <summary>Frame review history ({reviews.length} review passes)</summary>
    <pre style={{ whiteSpace: 'pre-wrap', maxHeight: 360, overflow: 'auto' }}>{text}</pre>
  </details>
}
