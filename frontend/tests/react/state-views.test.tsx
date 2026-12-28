import { cleanup, fireEvent, render, screen } from '@testing-library/react'
import { afterEach, describe, expect, it, vi } from 'vitest'
import { EmptyState, ErrorState, LoadingState } from '../../src/StateViews'

afterEach(() => { cleanup() })

describe('shared state views', () => {
  it('loading state is a polite status region', () => {
    render(<LoadingState message="Loading languages…" />)
    const status = screen.getByRole('status')
    expect(status.tagName).toBe('P')
    expect(status.getAttribute('aria-live')).toBe('polite')
    expect(status.textContent).toBe('Loading languages…')
    expect(status.className).toContain('state-view--loading')
  })

  it('empty state preserves the element and class a screen already used', () => {
    render(
      <ul>
        <EmptyState as="li" className="settings-empty" message="No skills are available." />
      </ul>,
    )
    const item = screen.getByText('No skills are available.')
    expect(item.tagName).toBe('LI')
    expect(item.className).toBe('settings-empty')
    expect(item.getAttribute('role')).toBeNull()
  })

  it('empty state announces itself when given role="status"', () => {
    render(<EmptyState as="div" className="model-catalog-empty" role="status" message="No models found." />)
    const status = screen.getByRole('status')
    expect(status.tagName).toBe('DIV')
    expect(status.className).toBe('model-catalog-empty')
    expect(status.getAttribute('aria-live')).toBe('polite')
    expect(status.textContent).toBe('No models found.')
  })

  it('error state is an alert with a working retry button', () => {
    const onRetry = vi.fn()
    render(<ErrorState message="Couldn’t load saved conversations." onRetry={onRetry} />)
    const alert = screen.getByRole('alert')
    expect(alert.textContent).toContain('Couldn’t load saved conversations.')
    fireEvent.click(screen.getByRole('button', { name: 'Retry' }))
    expect(onRetry).toHaveBeenCalledOnce()
  })

  it('error state preserves a custom role, class and retry label', () => {
    const onRetry = vi.fn()
    render(
      <ErrorState
        className="conversation-list-error"
        role="note"
        message={<>Couldn’t load saved conversations. Offline</>}
        onRetry={onRetry}
        retryLabel="Try again"
      />,
    )
    const note = screen.getByRole('note')
    expect(note.className).toBe('conversation-list-error')
    expect(note.textContent).toBe('Couldn’t load saved conversations. Offline Try again')
    fireEvent.click(screen.getByRole('button', { name: 'Try again' }))
    expect(onRetry).toHaveBeenCalledOnce()
  })

  it('error state without onRetry renders no button', () => {
    render(<ErrorState className="model-catalog-empty" role="status" message="Catalog unavailable." />)
    const status = screen.getByRole('status')
    expect(status.getAttribute('aria-live')).toBe('polite')
    expect(screen.queryByRole('button')).toBeNull()
  })
})
