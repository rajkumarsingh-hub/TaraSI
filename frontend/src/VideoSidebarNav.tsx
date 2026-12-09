import { useEffect } from 'react'
import { dispatchBridgeEvent } from './bridgeEvent'

export default function VideoSidebarNav({ mount }: { mount: HTMLElement }) {
  useEffect(() => {
    const doc = mount.ownerDocument
    const onOpen = (event: Event) => {
      const detail = (event as CustomEvent<{ view?: string; section?: string }>).detail
      if (detail?.view !== 'library' || !['images', 'videos', 'characters', 'bin'].includes(detail.section || '')) return
      const section = detail.section!
      const panels: Record<string, string> = { images: 'studioImagesContent', videos: 'studioVideosContent', characters: 'studioCharactersContent', bin: 'studioBinContent' }
      for (const [name, id] of Object.entries(panels)) {
        const panel = doc.getElementById(id)
        if (panel) panel.hidden = name !== section
      }
      // Each time the Characters library is opened, return to its gallery.
      // A prior details/editor screen must not remain visible alongside it.
      for (const id of ['videoCharacterDetailsContent', 'videoCharacterFormContent']) {
        const panel = doc.getElementById(id)
        if (panel) panel.hidden = true
      }
      for (const button of doc.querySelectorAll<HTMLButtonElement>('[data-studio-section]')) button.setAttribute('aria-current', button.dataset.studioSection === section ? 'page' : 'false')
      // The legacy sidebar used to set the workspace heading as part of its
      // navigation handler. The React-owned sidebar must publish that state
      // itself (the legacy controller deliberately exits when React owns it).
      const labels: Record<string, string> = { images: 'Images', videos: 'Videos', characters: 'Characters', bin: 'Temporary Bin' }
      const heading = doc.getElementById('workspaceTitle')
      const subtitle = doc.getElementById('workspaceSubtitle')
      if (heading) dispatchBridgeEvent(heading, 'tara:workspace-title', { text: `Video Studio - ${labels[section]}` })
      if (subtitle) dispatchBridgeEvent(subtitle, 'tara:workspace-subtitle', {
        text: section === 'bin' ? 'Restore or permanently remove studio items' : `Manage ${labels[section].toLowerCase()} in the studio library`,
      })
    }
    doc.addEventListener('tara:open-video-studio', onOpen)
    return () => doc.removeEventListener('tara:open-video-studio', onOpen)
  }, [mount])

  const openStudio = () => dispatchBridgeEvent(mount.ownerDocument, 'tara:open-video-studio', { view: 'settings' })
  const openLibrary = (section: string) => dispatchBridgeEvent(mount.ownerDocument, 'tara:open-video-studio', { view: 'library', section })
  const newProject = () => dispatchBridgeEvent(mount.ownerDocument, 'tara:video-new-project-request')
  return <>
    <button type="button" id="videoSidebarStudio" aria-expanded="true" aria-current="page" aria-controls="studioSidebarSubmenu" onClick={openStudio}>
      <span className="nav-icon" aria-hidden="true"><svg viewBox="0 0 160 120" fill="none" stroke="currentColor" strokeWidth="4" strokeLinecap="round" strokeLinejoin="round">
        <path d="M29 91V18a9 9 0 0 1 9-9h67a9 9 0 0 1 9 9v13M114 59v24a8 8 0 0 1-8 8H65" />
        <path d="M114 31 145 21q5-3 5 3v54q0 6-5 3l-31-22z" />
        <path d="M44 32h12v9q8 1 14 6l8-7 7 7-7 8q6 7 7 14h10v12H85q-1 8-7 14l7 8-8 8-8-7q-6 5-14 6v8H44v-8q-8-1-15-6l-7 7-8-8 7-8q-5-6-6-14H6V69h9q1-8 6-14l-6-8 7-7 8 6q7-5 14-6z" fill="var(--paper)" />
        <circle cx="49.5" cy="75" r="13" fill="var(--paper)" />
      </svg></span><span>Studio Settings</span>
    </button>
    <div className="studio-sidebar-submenu" id="studioSidebarSubmenu" aria-label="Studio Settings">
      <button type="button" id="studioSidebarImages" data-studio-section="images" aria-current="false" onClick={() => openLibrary('images')}>Images</button>
      <button type="button" id="studioSidebarVideos" data-studio-section="videos" aria-current="false" onClick={() => openLibrary('videos')}>Videos</button>
      <button type="button" id="studioSidebarCharacters" data-studio-section="characters" aria-current="false" onClick={() => openLibrary('characters')}>Characters</button>
    </div>
    <button type="button" id="videoSidebarNewProject" onClick={newProject}>
      <span className="nav-icon" aria-hidden="true"><svg viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.7" strokeLinecap="round" strokeLinejoin="round">
        <path d="M5 2.5h10l5 5v14H5z" /><path d="M15 2.5v5h5" /><circle cx="12" cy="14" r="4.6" /><path d="m11 11.8 3.4 2.2-3.4 2.2z" />
      </svg></span><span>New Project</span>
    </button>
  </>
}
