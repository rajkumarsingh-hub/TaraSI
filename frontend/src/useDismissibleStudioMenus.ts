import { useEffect } from 'react'

export function useDismissibleStudioMenus(mount: HTMLElement) {
  useEffect(() => {
    const doc = mount.ownerDocument
    const closeOutsideMenu = (event: Event) => {
      const target = event.target
      if (!(target instanceof Node)) return
      doc.querySelectorAll<HTMLDetailsElement>('.studio-card-menu[open]').forEach(menu => {
        if (!menu.contains(target)) menu.open = false
      })
    }
    const closeWhenPointerLeavesTile = (event: PointerEvent) => {
      const target = event.target
      if (!(target instanceof Node)) return
      doc.querySelectorAll<HTMLDetailsElement>('.studio-card-menu[open]').forEach(menu => {
        const tile = menu.closest('.studio-media-card, .studio-character-card-wrap')
        if (!tile?.contains(target)) menu.open = false
      })
    }
    const closeOnEscape = (event: KeyboardEvent) => {
      if (event.key !== 'Escape') return
      doc.querySelectorAll<HTMLDetailsElement>('.studio-card-menu[open]').forEach(menu => {
        menu.open = false
        menu.querySelector<HTMLElement>('summary')?.focus()
      })
    }
    doc.addEventListener('pointerdown', closeOutsideMenu, true)
    doc.addEventListener('focusin', closeOutsideMenu, true)
    doc.addEventListener('pointermove', closeWhenPointerLeavesTile, true)
    doc.addEventListener('keydown', closeOnEscape, true)
    return () => {
      doc.removeEventListener('pointerdown', closeOutsideMenu, true)
      doc.removeEventListener('focusin', closeOutsideMenu, true)
      doc.removeEventListener('pointermove', closeWhenPointerLeavesTile, true)
      doc.removeEventListener('keydown', closeOnEscape, true)
    }
  }, [mount])
}
