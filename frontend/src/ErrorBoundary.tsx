import { Component, Fragment, type ErrorInfo, type KeyboardEvent, type ReactNode } from 'react'

type Props = {
  children: ReactNode
  /** Human-readable name of the guarded view, used in the fallback message. */
  label?: string
  /**
   * Render the fallback as inline elements. Needed when the guarded view is
   * mounted inside a <button>, <select> or list, where block elements and a
   * nested <button> would be invalid HTML.
   */
  inline?: boolean
  /** Custom fallback; receives a retry callback that remounts the children. */
  fallback?: (retry: () => void) => ReactNode
  /**
   * When any of these values changes while the boundary is showing its
   * fallback, the boundary resets and renders the children again.
   */
  resetKeys?: readonly unknown[]
}

type State = { error: Error | null; attempt: number }

// Recoverable render-error boundary. Tara mounts each workspace view as its
// own portal root (see WorkspacePortals), so wrapping every root in one of
// these keeps a crash in one screen from blanking the whole app, and the
// retry button remounts just that view.
//
// Note: this only recovers from React render errors. There is currently no
// frontend wiring to restart a dead backend worker (no restart_worker invoke
// or worker-death event is exposed to the frontend; only worker-progress /
// worker-request-completed progress events exist), so worker recovery is
// deliberately not attempted here.
export default class ErrorBoundary extends Component<Props, State> {
  state: State = { error: null, attempt: 0 }

  static getDerivedStateFromError(error: Error): Partial<State> {
    return { error }
  }

  componentDidCatch(error: Error, info: ErrorInfo) {
    // Keep the diagnostic useful without logging view contents (conversation
    // titles, prompts, etc. never reach the log through this boundary).
    console.error(`Tara view render failed${this.props.label ? `: ${this.props.label}` : ''}`, error, info.componentStack)
  }

  componentDidUpdate(previous: Props) {
    if (!this.state.error || !this.props.resetKeys) return
    const previousKeys = previous.resetKeys ?? []
    const changed = this.props.resetKeys.length !== previousKeys.length
      || this.props.resetKeys.some((key, index) => !Object.is(key, previousKeys[index]))
    if (changed) this.retry()
  }

  retry = () => {
    this.setState((state) => ({ error: null, attempt: state.attempt + 1 }))
  }

  render() {
    if (!this.state.error) {
      // Keying by attempt forces a fresh mount of the children after a retry
      // instead of reusing state from the tree that threw.
      return <Fragment key={this.state.attempt}>{this.props.children}</Fragment>
    }
    if (this.props.fallback) return this.props.fallback(this.retry)
    const message = this.props.label
      ? `Something went wrong in ${this.props.label}.`
      : 'Something went wrong.'
    if (this.props.inline) {
      const onKeyDown = (event: KeyboardEvent) => {
        if (event.key === 'Enter' || event.key === ' ') {
          event.preventDefault()
          this.retry()
        }
      }
      return (
        <span className="error-boundary-fallback error-boundary-fallback--inline" role="alert">
          {message}{' '}
          <span
            className="error-boundary-retry"
            role="button"
            tabIndex={0}
            onClick={this.retry}
            onKeyDown={onKeyDown}
          >
            Try again
          </span>
        </span>
      )
    }
    return (
      <div className="error-boundary-fallback" role="alert">
        <p>{message}</p>
        <button type="button" className="error-boundary-retry" onClick={this.retry}>
          Try again
        </button>
      </div>
    )
  }
}
