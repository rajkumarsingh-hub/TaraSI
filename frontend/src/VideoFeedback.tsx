import { useEffect, useState } from 'react'

type FeedbackState = { message: string; state: string }

export default function VideoFeedback({ mount }: { mount: HTMLElement }) {
  const [feedback, setFeedback] = useState<FeedbackState>({ message: mount.textContent || '', state: mount.dataset.state || '' })
  useEffect(() => {
    const onUpdate = (event: Event) => setFeedback((event as CustomEvent<FeedbackState>).detail || { message: '', state: '' })
    mount.addEventListener('tara:video-feedback-state', onUpdate)
    return () => mount.removeEventListener('tara:video-feedback-state', onUpdate)
  }, [mount])
  useEffect(() => {
    if (feedback.state) mount.dataset.state = feedback.state
    else delete mount.dataset.state
  }, [feedback, mount])
  return <>{feedback.message}</>
}
