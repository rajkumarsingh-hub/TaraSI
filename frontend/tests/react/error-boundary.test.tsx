import { cleanup, fireEvent, render, screen } from '@testing-library/react'
import { afterEach, describe, expect, it, vi } from 'vitest'
import ErrorBoundary from '../../src/ErrorBoundary'

afterEach(() => { cleanup(); vi.restoreAllMocks() })

function silenceRenderErrors() {
  return vi.spyOn(console, 'error').mockImplementation(() => {})
}

describe('error boundary', () => {
  it('renders children when nothing throws', () => {
    render(<ErrorBoundary><p>Workspace</p></ErrorBoundary>)
    expect(screen.getByText('Workspace')).toBeTruthy()
    expect(screen.queryByRole('alert')).toBeNull()
  })

  it('shows a recoverable alert fallback and retry remounts the view', () => {
    const log = silenceRenderErrors()
    let shouldThrow = true
    function Flaky() {
      if (shouldThrow) throw new Error('boom')
      return <p>Recovered</p>
    }
    render(<ErrorBoundary label="the video studio"><Flaky /></ErrorBoundary>)
    const alert = screen.getByRole('alert')
    expect(alert.textContent).toContain('Something went wrong in the video studio.')
    expect(log).toHaveBeenCalled()
    shouldThrow = false
    fireEvent.click(screen.getByRole('button', { name: 'Try again' }))
    expect(screen.getByText('Recovered')).toBeTruthy()
    expect(screen.queryByRole('alert')).toBeNull()
  })

  it('uses a generic message without a label', () => {
    silenceRenderErrors()
    function Bomb(): never { throw new Error('boom') }
    render(<ErrorBoundary><Bomb /></ErrorBoundary>)
    expect(screen.getByRole('alert').textContent).toContain('Something went wrong.')
  })

  it('renders an inline fallback with a keyboard-operable retry', () => {
    silenceRenderErrors()
    let shouldThrow = true
    function Flaky() {
      if (shouldThrow) throw new Error('boom')
      return <span>Label</span>
    }
    const { container } = render(
      <button type="button"><ErrorBoundary inline><Flaky /></ErrorBoundary></button>,
    )
    const alert = screen.getByRole('alert')
    expect(alert.tagName).toBe('SPAN')
    // No nested <button> inside the host button.
    expect(container.querySelectorAll('button')).toHaveLength(1)
    shouldThrow = false
    fireEvent.keyDown(screen.getByRole('button', { name: 'Try again' }), { key: 'Enter' })
    expect(screen.getByText('Label')).toBeTruthy()
  })

  it('supports a custom fallback that receives the retry callback', () => {
    silenceRenderErrors()
    let shouldThrow = true
    function Flaky() {
      if (shouldThrow) throw new Error('boom')
      return <p>Back</p>
    }
    render(
      <ErrorBoundary fallback={(retry) => <button type="button" onClick={retry}>Reload view</button>}>
        <Flaky />
      </ErrorBoundary>,
    )
    shouldThrow = false
    fireEvent.click(screen.getByRole('button', { name: 'Reload view' }))
    expect(screen.getByText('Back')).toBeTruthy()
  })

  it('resets when resetKeys change', () => {
    silenceRenderErrors()
    let shouldThrow = true
    function Flaky() {
      if (shouldThrow) throw new Error('boom')
      return <p>Fresh</p>
    }
    const { rerender } = render(
      <ErrorBoundary resetKeys={['project-1']}><Flaky /></ErrorBoundary>,
    )
    expect(screen.getByRole('alert')).toBeTruthy()
    shouldThrow = false
    rerender(<ErrorBoundary resetKeys={['project-2']}><Flaky /></ErrorBoundary>)
    expect(screen.getByText('Fresh')).toBeTruthy()
  })
})
