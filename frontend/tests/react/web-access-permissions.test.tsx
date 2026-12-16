import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react'
import { afterEach, describe, expect, it, vi } from 'vitest'
import ApprovalSettings from '../../src/ApprovalSettings'

afterEach(() => {
  cleanup()
  document.body.replaceChildren()
  vi.unstubAllGlobals()
})

describe('web access permission settings', () => {
  it('shows three protocol and scope grants and saves a selected grant without a site URL', async () => {
    const calls: Array<[string, RequestInit | undefined]> = []
    vi.stubGlobal('fetch', vi.fn(async (url: string, options?: RequestInit) => {
      calls.push([url, options])
      if (url === '/api/settings') return { ok: true, json: async () => ({ web_permissions: {} }) }
      return { ok: true, json: async () => ({ saved: true }) }
    }))
    const mount = document.createElement('ul')
    document.body.append(mount)
    render(<ApprovalSettings mount={mount} />)

    expect(await screen.findByRole('checkbox', { name: 'Allow Public HTTP and HTTPS websites · GET only' })).toBeTruthy()
    const boxes = screen.getAllByRole('checkbox')
    expect(boxes).toHaveLength(3)
    expect(boxes.every(box => !(box as HTMLInputElement).checked)).toBe(true)

    fireEvent.click(screen.getByRole('checkbox', { name: 'Allow Public HTTP and HTTPS websites · All standard methods' }))
    await waitFor(() => expect(calls.some(([url]) => url === '/api/settings/web-permission')).toBe(true))
    const request = calls.find(([url]) => url === '/api/settings/web-permission')?.[1]
    expect(JSON.parse(String(request?.body))).toEqual({ permission: 'web_access.public_all_methods', enabled: true })
    expect(String(request?.body)).not.toMatch(/https?:\/\//)
  })
})
