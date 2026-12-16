import { useEffect, useState } from 'react'
import { dispatchBridgeEvent } from './bridgeEvent'

type ReviewState = { approvalPercent: string; maxIterations: string }
type Props = { mount: HTMLElement; initialState: ReviewState }

export default function ReviewThresholdSettings({ mount, initialState }: Props) {
  const [state, setState] = useState(initialState)
  const [saving, setSaving] = useState(false)

  useEffect(() => {
    const sync = (event: Event) => {
      const next = (event as CustomEvent<ReviewState>).detail
      if (next) setState(next)
    }
    mount.addEventListener('tara:review-settings-state', sync)
    return () => {
      mount.removeEventListener('tara:review-settings-state', sync)
    }
  }, [mount])

  const requestSave = async () => {
    const approvalPercent = Number(state.approvalPercent)
    const maxIterations = Number(state.maxIterations)
    const feedback = (text: string) => dispatchBridgeEvent(mount.ownerDocument.getElementById('modelCapabilityFeedback') || mount, 'tara:model-status-text', { text })
    if (!Number.isInteger(approvalPercent) || approvalPercent < 0 || approvalPercent > 100) {
      feedback('Enter an approval percentage from 0 to 100.')
      return
    }
    if (!Number.isInteger(maxIterations) || maxIterations < 1 || maxIterations > 3) {
      feedback('Enter between 1 and 3 total versions.')
      return
    }
    setSaving(true)
    feedback('Saving video review settings…')
    try {
      const response = await fetch('/api/settings/model-capabilities', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ review_approval_percent: approvalPercent, review_max_iterations: maxIterations }),
      })
      const result = await response.json()
      if (!response.ok) throw new Error(result.error || 'Could not save video review settings.')
      setState({ approvalPercent: String(result.review_approval_percent ?? approvalPercent), maxIterations: String(result.review_max_iterations ?? maxIterations) })
      feedback(`Review threshold saved at ${approvalPercent}% with up to ${maxIterations} total versions.`)
    } catch (error) {
      feedback(`Review settings were not saved. ${error instanceof Error ? error.message : 'Try again.'}`)
    } finally {
      setSaving(false)
    }
  }

  return <>
    <label htmlFor="videoReviewApprovalPercent">Frame approval percentage (0–100)
      <input
        type="number"
        id="videoReviewApprovalPercent"
        min="0"
        max="100"
        step="1"
        value={state.approvalPercent}
        aria-describedby="modelCapabilityFeedback"
        onChange={(event) => setState((current) => ({ ...current, approvalPercent: event.currentTarget.value }))}
      />
    </label>
    <label htmlFor="videoReviewMaxIterations">Maximum versions (1–3)
      <input
        type="number"
        id="videoReviewMaxIterations"
        min="1"
        max="3"
        step="1"
        value={state.maxIterations}
        aria-describedby="modelCapabilityFeedback"
        onChange={(event) => setState((current) => ({ ...current, maxIterations: event.currentTarget.value }))}
      />
    </label>
    <button className="memory-close" id="saveVideoReviewApproval" type="button" disabled={saving} onClick={requestSave}>Save review settings</button>
    <small>Each version is scored once. A version passes when continuity and estimated prompt match both meet the frame approval percentage. Failed sections use the best available version after the limit. Prompt match is a model estimate, not a calibrated accuracy guarantee.</small>
  </>
}
