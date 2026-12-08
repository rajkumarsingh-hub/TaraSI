import { useEffect, useRef, useState } from 'react'
import { dispatchBridgeEvent } from './bridgeEvent'

type ReplyMode = 'casual' | 'formal'

type Props = {
  legacySelect: HTMLSelectElement
  initialMode: ReplyMode
  pickerElement?: HTMLElement
}

export default function ReplyStyleControl({ legacySelect, initialMode, pickerElement }: Props) {
  const [mode, setMode] = useState<ReplyMode>(initialMode)
  const [open, setOpen] = useState(false)
  const [saving, setSaving] = useState(false)
  const triggerRef = useRef<HTMLButtonElement>(null)
  const selectedOptionRef = useRef<HTMLButtonElement>(null)
  const picker = pickerElement || legacySelect.closest<HTMLElement>('#responseModePicker')

  useEffect(() => {
    const ownerDocument = legacySelect.ownerDocument
    const onPreferencesLoaded = () => {
      setMode(legacySelect.value === 'formal' ? 'formal' : 'casual')
      setOpen(false)
      setSaving(false)
    }
    const onSaving = (event: Event) => {
      setSaving((event as CustomEvent<{ saving: boolean }>).detail.saving)
    }
    const onPointerDown = (event: PointerEvent) => {
      if (event.target instanceof ownerDocument.defaultView!.Node && !picker?.contains(event.target)) {
        setOpen(false)
      }
    }
    const onKeyDown = (event: KeyboardEvent) => {
      if (event.key === 'Escape' && open) {
        setOpen(false)
        triggerRef.current?.focus()
      }
    }

    legacySelect.addEventListener('tara:preferences-loaded', onPreferencesLoaded)
    legacySelect.addEventListener('tara:reply-style-saving', onSaving)
    ownerDocument.addEventListener('pointerdown', onPointerDown)
    ownerDocument.addEventListener('keydown', onKeyDown)
    return () => {
      legacySelect.removeEventListener('tara:preferences-loaded', onPreferencesLoaded)
      legacySelect.removeEventListener('tara:reply-style-saving', onSaving)
      ownerDocument.removeEventListener('pointerdown', onPointerDown)
      ownerDocument.removeEventListener('keydown', onKeyDown)
    }
  }, [legacySelect, open, picker])

  useEffect(() => {
    if (open) selectedOptionRef.current?.focus()
  }, [open])

  const chooseMode = async (nextMode: ReplyMode) => {
    if (saving || nextMode === mode) {
      setOpen(false)
      return
    }
    const previousMode = mode
    setMode(nextMode)
    setOpen(false)
    setSaving(true)
    triggerRef.current?.focus()
    legacySelect.value = nextMode
    try {
      const response = await fetch('/api/preferences', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ response_mode: nextMode }),
      })
      const result = await response.json()
      if (!response.ok) throw new Error(result.error || 'Could not save the reply style.')
      const savedMode: ReplyMode = result.response_mode === 'formal' ? 'formal' : 'casual'
      setMode(savedMode)
      legacySelect.value = savedMode
      dispatchBridgeEvent(legacySelect.ownerDocument.getElementById('toast') || legacySelect, 'tara:toast-show', { message: `Reply style set to ${savedMode}.` })
    } catch (error) {
      setMode(previousMode)
      legacySelect.value = previousMode
      const message = error instanceof Error ? error.message : 'Could not save the reply style.'
      dispatchBridgeEvent(legacySelect.ownerDocument.getElementById('toast') || legacySelect, 'tara:toast-show', { message })
    } finally {
      setSaving(false)
    }
  }

  const moveOptionFocus = (event: React.KeyboardEvent<HTMLButtonElement>) => {
    const optionButtons = Array.from(picker?.querySelectorAll<HTMLButtonElement>('#responseModeOptions [role="option"]') || [])
    const currentIndex = optionButtons.indexOf(event.currentTarget)
    if (currentIndex < 0 || !optionButtons.length) return
    let nextIndex = currentIndex
    if (event.key === 'ArrowDown' || event.key === 'ArrowRight') nextIndex = (currentIndex + 1) % optionButtons.length
    else if (event.key === 'ArrowUp' || event.key === 'ArrowLeft') nextIndex = (currentIndex - 1 + optionButtons.length) % optionButtons.length
    else if (event.key === 'Home') nextIndex = 0
    else if (event.key === 'End') nextIndex = optionButtons.length - 1
    else return
    event.preventDefault()
    optionButtons[nextIndex].focus()
  }

  return (
    <>
      <button
        ref={triggerRef}
        className="mode-select mode-trigger"
        id="responseModeTrigger"
        type="button"
        aria-label="Tara reply style"
        aria-haspopup="listbox"
        aria-expanded={open}
        disabled={saving}
        onClick={() => setOpen((value) => !value)}
      >
        {mode === 'formal' ? 'Formal' : 'Casual'}
      </button>
      <div
        className="mode-options"
        id="responseModeOptions"
        role="listbox"
        aria-label="Tara reply style options"
        hidden={!open}
      >
        {(['casual', 'formal'] as const).map((value) => (
          <button
            key={value}
            ref={mode === value ? selectedOptionRef : undefined}
            className="mode-option"
            type="button"
            role="option"
            data-value={value}
            aria-selected={mode === value}
            tabIndex={mode === value ? 0 : -1}
            disabled={saving}
            onKeyDown={moveOptionFocus}
            onClick={() => chooseMode(value)}
          >
            {value === 'formal' ? 'Formal' : 'Casual'}
          </button>
        ))}
      </div>
    </>
  )
}
