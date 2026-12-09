/** Detect the packaged webview even when its private IPC marker is not ready. */
export function isTauriRuntime(view: Window | null = typeof window === 'undefined' ? null : window): boolean {
  return Boolean(view && (view.location.protocol === 'tauri:' || (view as Window & { __TAURI_INTERNALS__?: unknown }).__TAURI_INTERNALS__))
}
