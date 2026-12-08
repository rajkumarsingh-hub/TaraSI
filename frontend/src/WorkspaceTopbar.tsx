import { useCallback, useLayoutEffect, useState } from 'react'
import ConnectionStatus from './ConnectionStatus'
import LanguageStatus from './LanguageStatus'
import ReplyStyleControl from './ReplyStyleControl'
import WorkspaceHeading from './WorkspaceHeading'

type Props = {
  legacySelect: HTMLSelectElement
  title: string
  subtitle: string
  shell: HTMLElement
  videoDialog: HTMLElement
  settingsDialog: HTMLElement
  body: HTMLElement
}

export default function WorkspaceTopbar({ legacySelect, title, subtitle, shell, videoDialog, settingsDialog, body }: Props) {
  const [picker, setPicker] = useState<HTMLDivElement | null>(null)
  const [connection, setConnection] = useState<HTMLDivElement | null>(null)
  const capturePicker = useCallback((node: HTMLDivElement | null) => setPicker(node), [])
  const captureConnection = useCallback((node: HTMLDivElement | null) => setConnection(node), [])

  useLayoutEffect(() => {
    picker?.append(legacySelect)
  }, [picker, legacySelect])

  useLayoutEffect(() => {
    const toggleSidebar = (event: Event) => shell.classList.toggle('sidebar-collapsed', Boolean((event as CustomEvent<{ collapsed?: boolean }>).detail?.collapsed))
    const setSidebarMode = (event: Event) => {
      const mode = (event as CustomEvent<{ mode?: string }>).detail?.mode
      shell.ownerDocument.getElementById('chatSidebarContent')?.classList.toggle('hidden', mode !== 'chat')
      shell.ownerDocument.getElementById('videoSidebarContent')?.classList.toggle('hidden', mode !== 'video')
    }
    const setMainNavigation = (event: Event) => {
      const active = (event as CustomEvent<{ active?: string }>).detail?.active || ''
      for (const button of shell.ownerDocument.querySelectorAll<HTMLButtonElement>('.utility-destination[data-main-nav="true"]')) {
        if (button.id === active) button.setAttribute('aria-current', 'page')
        else button.removeAttribute('aria-current')
      }
    }
    const showChat = () => {
      videoDialog.classList.add('hidden'); settingsDialog.classList.add('hidden'); body.classList.remove('workspace-open')
      setSidebarMode(new CustomEvent('tara:workspace-sidebar-mode', { detail: { mode: 'chat' } }))
    }
    const showSettings = () => {
      videoDialog.classList.add('hidden'); settingsDialog.classList.remove('hidden'); body.classList.add('workspace-open')
    }
    const openVideo = (event: Event) => {
      settingsDialog.classList.add('hidden'); videoDialog.classList.remove('hidden'); body.classList.add('workspace-open')
      const view = (event as CustomEvent<{ view?: string }>).detail?.view || 'project'
      videoDialog.classList.toggle('studio-settings-only', view !== 'project')
      videoDialog.classList.toggle('studio-library-only', view === 'library')
      videoDialog.classList.toggle('new-project-mode', view === 'project')
      setSidebarMode(new CustomEvent('tara:workspace-sidebar-mode', { detail: { mode: 'video' } }))
    }
    const showChatListener = () => showChat()
    const showSettingsListener = () => showSettings()
    const doc = shell.ownerDocument
    doc.addEventListener('tara:toggle-sidebar', toggleSidebar)
    doc.addEventListener('tara:workspace-sidebar-mode', setSidebarMode)
    doc.addEventListener('tara:main-navigation-state', setMainNavigation)
    doc.addEventListener('tara:workspace-show-chat', showChatListener)
    doc.addEventListener('tara:workspace-show-settings', showSettingsListener)
    doc.addEventListener('tara:open-video-studio', openVideo)
    return () => {
      doc.removeEventListener('tara:toggle-sidebar', toggleSidebar)
      doc.removeEventListener('tara:workspace-sidebar-mode', setSidebarMode)
      doc.removeEventListener('tara:main-navigation-state', setMainNavigation)
      doc.removeEventListener('tara:workspace-show-chat', showChatListener)
      doc.removeEventListener('tara:workspace-show-settings', showSettingsListener)
      doc.removeEventListener('tara:open-video-studio', openVideo)
    }
  }, [body, shell, settingsDialog, videoDialog])

  return <>
    <div><WorkspaceHeading title={title} subtitle={subtitle} /></div>
    <div className="top-right">
      <div ref={captureConnection} className="connection" id="connection">
        {connection && <ConnectionStatus mount={connection} />}
      </div>
      <span className="language-chip" id="languageStatus"><LanguageStatus /></span>
      <div className="mode-control"><span>Reply style</span>
        <div ref={capturePicker} className="mode-picker" id="responseModePicker">
          {picker && <ReplyStyleControl
            legacySelect={legacySelect}
            pickerElement={picker}
            initialMode={legacySelect.value === 'formal' ? 'formal' : 'casual'}
          />}
        </div>
      </div>
    </div>
  </>
}
