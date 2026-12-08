import { useEffect, useState, type FormEvent } from 'react'
import { dispatchBridgeEvent } from './bridgeEvent'
import { requestConfirmation } from './confirmRequest'

export default function SkillDownloadForm({ mount }: { mount: HTMLFormElement }) {
  const [name, setName] = useState('')
  const [url, setUrl] = useState('')
  const [pending, setPending] = useState(false)

  const download = async (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault()
    const normalizedName = name.trim()
    const endpoint = url.trim()
    if (!normalizedName || !endpoint) return notify('Add a skill name and public HTTP or HTTPS URL.')
    if (!/^https?:\/\//i.test(endpoint)) return notify('Skill downloads use public HTTP or HTTPS URLs.')
    if (!await requestConfirmation(mount.ownerDocument, `Download plain-text skill instructions from ${endpoint}? The downloaded skill will start disabled.`)) return
    setPending(true)
    try {
      const response = await fetch('/api/skills/download', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ name: normalizedName, url: endpoint }),
      })
      const result = await response.json()
      if (!response.ok) throw new Error(result.error || 'Could not download the skill.')
      const settingsResponse = await fetch('/api/settings', { cache: 'no-store' })
      const settings = await settingsResponse.json()
      if (!settingsResponse.ok) throw new Error(settings.error || 'The skill was downloaded, but the library could not be refreshed.')
      const list = mount.ownerDocument.getElementById('skillsList')
      if (list) {
        const nextState = { skills: Array.isArray(settings.skills) ? settings.skills : [] }
        list.dataset.skillsState = JSON.stringify(nextState)
        dispatchBridgeEvent(list, 'tara:skills-state', nextState)
      }
      setName('')
      setUrl('')
      notify('Skill added to the library, disabled until you turn it on.')
    } catch (error) {
      notify(error instanceof Error ? error.message : 'Could not download the skill.')
    } finally {
      setPending(false)
    }
  }

  useEffect(() => {
    const handleSubmit = (event: Event) => { void download(event as unknown as FormEvent<HTMLFormElement>) }
    mount.addEventListener('submit', handleSubmit)
    return () => mount.removeEventListener('submit', handleSubmit)
  }, [mount, download])

  const notify = (message: string) => dispatchBridgeEvent(mount.ownerDocument.getElementById('toast') || mount, 'tara:toast-show', { message })

  return <>
    <input id="skillName" maxLength={100} placeholder="Skill name" aria-label="Skill name" value={name} disabled={pending} onChange={(event) => setName(event.currentTarget.value)} />
    <input id="skillUrl" type="url" placeholder="http:// or https:// public skill URL" aria-label="Public HTTP or HTTPS skill URL" value={url} disabled={pending} onChange={(event) => setUrl(event.currentTarget.value)} />
    <button type="submit" disabled={pending}>{pending ? 'Downloading…' : 'Download'}</button>
  </>
}
