import { render, screen } from '@testing-library/react'
import { describe, expect, it, vi } from 'vitest'
import ModelLicences from '../../src/ModelLicences'
import { licenceBadge, monetisedOutputWarning, type LicenceEntry } from '../../src/modelLicenceData'

const base: LicenceEntry = {
  id: 'flux2-klein-9b', name: 'FLUX.2 Klein 9B',
  licence_name: 'FLUX Non-Commercial License',
  commercial_use: 'not_allowed', commercial_outputs: 'not_allowed',
  badge: 'Non-commercial', commercial_safe: false, notice: 'notice',
  acceptance: { required: true, accepted: false },
}

describe('model licences', () => {
  it('badges and monetised warnings', () => {
    expect(licenceBadge(base)).toBe('Non-commercial')
    expect(monetisedOutputWarning(base)).toContain('NOT allowed')
    expect(monetisedOutputWarning({ ...base, commercial_outputs: 'allowed' })).toBe('')
    expect(monetisedOutputWarning({ ...base, commercial_outputs: 'conditional' }))
      .toContain('only under')
    expect(licenceBadge(null)).toBe('Licence unknown')
  })

  it('renders licence list, warning, acceptance and BYOM form', async () => {
    vi.stubGlobal('fetch', vi.fn(async () => ({
      ok: true,
      json: async () => ({ models: [base], disclaimer: 'Not legal advice.' }),
    })))
    render(<ModelLicences />)
    expect(await screen.findByText('FLUX.2 Klein 9B')).toBeTruthy()
    expect(screen.getByText('Non-commercial')).toBeTruthy()
    expect(screen.getByText(/monetised outputs are NOT allowed/)).toBeTruthy()
    expect(screen.getByRole('button', { name: /accept licence/i })).toBeTruthy()
    expect(screen.getByLabelText('Model source')).toBeTruthy()
    expect(screen.getByRole('button', { name: /register model/i })).toBeTruthy()
    vi.unstubAllGlobals()
  })
})
