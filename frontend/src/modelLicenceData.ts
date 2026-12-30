export type LicenceEntry = {
  id: string
  name: string
  version?: string
  kind?: string
  licence_name: string
  licence_url?: string
  commercial_use: string
  commercial_outputs: string
  conditions?: string
  revenue_threshold?: string
  gated?: boolean
  badge: string
  commercial_safe: boolean
  notice: string
  byom?: boolean
  acceptance?: { required: boolean; accepted: boolean; licence_changed?: boolean }
}

export function licenceBadge(entry?: LicenceEntry | null): string {
  if (!entry) return 'Licence unknown'
  return entry.badge || 'Licence unknown'
}

export function monetisedOutputWarning(entry?: LicenceEntry | null): string {
  if (!entry) return 'Licence unknown: treat monetised outputs as not allowed until verified.'
  if (entry.commercial_outputs === 'allowed') return ''
  if (entry.commercial_outputs === 'conditional') {
    return `${entry.name}: monetised outputs allowed only under its licence conditions.`
  }
  if (entry.commercial_outputs === 'not_allowed') {
    return `${entry.name}: monetised outputs are NOT allowed under its licence.`
  }
  return `${entry.name}: monetised outputs not verified; treat as not allowed.`
}
