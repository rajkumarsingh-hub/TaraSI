import { useEffect, useState } from 'react'

type Props = { element: HTMLElement; initialText: string }

export default function VoiceHint({ element, initialText }: Props) {
  const [text, setText] = useState(initialText)

  useEffect(() => {
    const update = (event: Event) => {
      const detail = (event as CustomEvent<{ text?: string }>).detail
      if (typeof detail?.text === 'string') setText(detail.text)
    }
    element.addEventListener('tara:voice-hint', update)
    return () => element.removeEventListener('tara:voice-hint', update)
  }, [element])

  return <>{text}</>
}
