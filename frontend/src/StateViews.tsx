import { createElement, type ReactNode } from 'react'

// Shared loading / empty / error placeholders.
//
// Screens historically hand-rolled these as one-off <p>/<div>/<li> strings
// with inconsistent roles. These components keep the exact element, class
// and text a screen already used (pass `as` and `className` to preserve
// them) while giving every state a consistent accessible role:
// loading -> role="status", error -> role="alert", empty -> plain text
// unless the screen already announced it (pass role="status").

type StateViewTag = 'div' | 'p' | 'li' | 'span'

type CommonProps = {
  message: ReactNode
  /** Element to render; match the element the screen used before. */
  as?: StateViewTag
  /** Replaces the default state-view classes, e.g. to keep existing styling. */
  className?: string
  role?: string
}

export function LoadingState({ message, as = 'p', className, role = 'status' }: CommonProps) {
  return createElement(
    as,
    { className: className ?? 'state-view state-view--loading', role, 'aria-live': 'polite' },
    message,
  )
}

export function EmptyState({ message, as = 'p', className, role }: CommonProps) {
  const props: Record<string, string> = {
    className: className ?? 'state-view state-view--empty',
  }
  if (role) {
    props.role = role
    if (role === 'status') props['aria-live'] = 'polite'
  }
  return createElement(as, props, message)
}

type ErrorStateProps = CommonProps & {
  onRetry?: () => void
  retryLabel?: string
}

export function ErrorState({
  message,
  as = 'div',
  className,
  role = 'alert',
  onRetry,
  retryLabel = 'Retry',
}: ErrorStateProps) {
  const props: Record<string, string> = {
    className: className ?? 'state-view state-view--error',
    role,
  }
  if (role === 'status') props['aria-live'] = 'polite'
  return createElement(
    as,
    props,
    message,
    onRetry ? ' ' : null,
    onRetry ? createElement('button', { type: 'button', onClick: onRetry }, retryLabel) : null,
  )
}
