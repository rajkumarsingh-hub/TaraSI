import { useCallback, useLayoutEffect, useState } from 'react'
import ConnectionStatus from './ConnectionStatus'
import ReplyStyleControl from './ReplyStyleControl'
import WorkspaceHeading from './WorkspaceHeading'
import { dispatchBridgeEvent } from './bridgeEvent'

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
    const preferredSidebarCollapsed = { current: shell.classList.contains('sidebar-collapsed') }
    const utilityPanel = { current: '' }
    const setSidebarCollapsed = (collapsed: boolean) => shell.classList.toggle('sidebar-collapsed', collapsed)
    const restoreSidebar = () => setSidebarCollapsed(preferredSidebarCollapsed.current)
    const memoryDialog = shell.ownerDocument.getElementById('memoryDialog')
    const toggleSidebar = (event: Event) => {
      preferredSidebarCollapsed.current = Boolean((event as CustomEvent<{ collapsed?: boolean }>).detail?.collapsed)
      setSidebarCollapsed(utilityPanel.current ? true : preferredSidebarCollapsed.current)
    }
    const setSidebarMode = (event: Event) => {
      const mode = (event as CustomEvent<{ mode?: string }>).detail?.mode
      shell.ownerDocument.getElementById('chatSidebarContent')?.classList.toggle('hidden', mode !== 'chat')
      shell.ownerDocument.getElementById('videoSidebarContent')?.classList.toggle('hidden', mode !== 'video')
      shell.ownerDocument.getElementById('imageSidebarContent')?.classList.toggle('hidden', mode !== 'image')
    }
    const imageDialog = shell.ownerDocument.getElementById('imageDialog')
    const setMainNavigation = (event: Event) => {
      const active = (event as CustomEvent<{ active?: string }>).detail?.active || ''
      for (const button of shell.ownerDocument.querySelectorAll<HTMLButtonElement>('.utility-destination[data-main-nav="true"]')) {
        if (button.id === active) button.setAttribute('aria-current', 'page')
        else button.removeAttribute('aria-current')
      }
    }
    const showChat = () => {
      utilityPanel.current = ''
      if (memoryDialog instanceof shell.ownerDocument.defaultView!.HTMLDialogElement && memoryDialog.open) memoryDialog.close()
      videoDialog.classList.add('hidden'); imageDialog?.classList.add('hidden'); settingsDialog.classList.add('hidden'); body.classList.remove('workspace-open')
      restoreSidebar()
      setSidebarMode(new CustomEvent('tara:workspace-sidebar-mode', { detail: { mode: 'chat' } }))
    }
    const showSettings = () => {
      utilityPanel.current = 'settings'
      if (memoryDialog instanceof shell.ownerDocument.defaultView!.HTMLDialogElement && memoryDialog.open) memoryDialog.close()
      videoDialog.classList.add('hidden'); imageDialog?.classList.add('hidden'); settingsDialog.classList.remove('hidden'); body.classList.add('workspace-open')
      setSidebarCollapsed(true)
    }
    const openVideo = (event: Event) => {
      imageDialog?.classList.add('hidden')
      const detail = (event as CustomEvent<{ view?: string; section?: string }>).detail
      utilityPanel.current = detail?.view === 'library' && detail.section === 'bin' ? 'bin' : ''
      if (memoryDialog instanceof shell.ownerDocument.defaultView!.HTMLDialogElement && memoryDialog.open) memoryDialog.close()
      settingsDialog.classList.add('hidden'); videoDialog.classList.remove('hidden'); body.classList.add('workspace-open')
      const view = detail?.view || 'project'
      videoDialog.classList.toggle('studio-settings-only', view === 'settings')
      videoDialog.classList.toggle('studio-library-only', view === 'library')
      videoDialog.classList.toggle('new-project-mode', view === 'project')
      videoDialog.classList.toggle('new-video-mode', view === 'new-video')
      if (utilityPanel.current) setSidebarCollapsed(true)
      else restoreSidebar()
      setSidebarMode(new CustomEvent('tara:workspace-sidebar-mode', { detail: { mode: 'video' } }))
    }
    const openImage = () => {
      utilityPanel.current = ''
      if (memoryDialog instanceof shell.ownerDocument.defaultView!.HTMLDialogElement && memoryDialog.open) memoryDialog.close()
      videoDialog.classList.add('hidden'); settingsDialog.classList.add('hidden'); imageDialog?.classList.remove('hidden')
      body.classList.add('workspace-open'); restoreSidebar()
      setSidebarMode(new CustomEvent('tara:workspace-sidebar-mode', { detail: { mode: 'image' } }))
    }
    const showMemory = () => {
      utilityPanel.current = 'memory'
      videoDialog.classList.add('hidden'); imageDialog?.classList.add('hidden'); settingsDialog.classList.add('hidden')
      body.classList.add('workspace-open')
      setSidebarCollapsed(true)
      const title = shell.ownerDocument.getElementById('workspaceTitle')
      const subtitle = shell.ownerDocument.getElementById('workspaceSubtitle')
      if (title) dispatchBridgeEvent(title, 'tara:workspace-title', { text: 'What Tara remembers' })
      if (subtitle) dispatchBridgeEvent(subtitle, 'tara:workspace-subtitle', { text: 'Review and manage Tara’s saved memories' })
      dispatchBridgeEvent(shell.ownerDocument, 'tara:main-navigation-state', { active: '' })
      if (memoryDialog instanceof shell.ownerDocument.defaultView!.HTMLDialogElement) {
        memoryDialog.classList.remove('hidden')
        if (!memoryDialog.open) memoryDialog.show()
      }
    }
    const memoryClosed = () => {
      memoryDialog?.classList.add('hidden')
      if (utilityPanel.current === 'memory') {
        showChat()
        dispatchBridgeEvent(shell.ownerDocument, 'tara:memory-close-request')
      }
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
    doc.addEventListener('tara:open-image-studio', openImage)
    doc.addEventListener('tara:workspace-show-memory', showMemory)
    memoryDialog?.addEventListener('close', memoryClosed)
    return () => {
      doc.removeEventListener('tara:toggle-sidebar', toggleSidebar)
      doc.removeEventListener('tara:workspace-sidebar-mode', setSidebarMode)
      doc.removeEventListener('tara:main-navigation-state', setMainNavigation)
      doc.removeEventListener('tara:workspace-show-chat', showChatListener)
      doc.removeEventListener('tara:workspace-show-settings', showSettingsListener)
      doc.removeEventListener('tara:open-video-studio', openVideo)
      doc.removeEventListener('tara:open-image-studio', openImage)
      doc.removeEventListener('tara:workspace-show-memory', showMemory)
      memoryDialog?.removeEventListener('close', memoryClosed)
    }
  }, [body, shell, settingsDialog, videoDialog])

  return <>
    <div><WorkspaceHeading title={title} subtitle={subtitle} /></div>
    <div className="top-right">
      <div ref={captureConnection} className="connection" id="connection">
        {connection && <ConnectionStatus mount={connection} />}
      </div>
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
