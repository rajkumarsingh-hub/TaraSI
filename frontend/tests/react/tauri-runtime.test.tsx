import { describe, expect, it } from 'vitest'
import { isTauriRuntime } from '../../src/isTauriRuntime'

describe('Tauri runtime detection', () => {
  it('recognizes a packaged tauri scheme before the internal IPC marker is available', () => {
    const earlyWebview = { location: { protocol: 'tauri:' } } as Window
    expect(isTauriRuntime(earlyWebview)).toBe(true)
  })

  it('recognizes the Tauri IPC marker on other supported origins', () => {
    const webview = { location: { protocol: 'http:' }, __TAURI_INTERNALS__: {} } as Window
    expect(isTauriRuntime(webview)).toBe(true)
  })

  it('does not classify ordinary browser pages as Tauri', () => {
    const browser = { location: { protocol: 'http:' } } as Window
    expect(isTauriRuntime(browser)).toBe(false)
  })
})
