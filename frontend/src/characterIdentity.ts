// Generic form placeholders only. A placeholder is an example of what to
// type; it is never saved as, or substituted into, a character identity.
export const identityPlaceholders = {
  name: 'Character name',
  scope: 'What the supplied references establish, and what to ignore.',
  proportions: 'Age, build, limb proportions and silhouette.',
  face: 'Face shape, skin tone, nose, brows and smile.',
  eyes: 'Eye size, shape, colour and expression.',
  hair: 'Hair colour, texture, length and silhouette.',
  forehead: 'Forehead details to preserve or omit.',
  clothing: 'Exact clothing, colours, graphics and footwear.',
  accessories: 'Jewellery, bands, carried items and other accessories.',
  palette: 'The character colour palette.',
  expression: 'Personality and typical expressions.',
  continuity: 'Details that must stay consistent, and details to exclude.',
  pose: 'Pose guidance. References establish identity, not a required pose.',
}
export type IdentityKey = keyof typeof identityPlaceholders
export type IdentityFields = Record<IdentityKey, string>
export const identityLabels: Record<IdentityKey, string> = {
  name: 'Character name', scope: 'Reference scope', proportions: 'Age and proportions',
  face: 'Face and skin', eyes: 'Eyes', hair: 'Hair', forehead: 'Forehead',
  clothing: 'Clothing and graphics', accessories: 'Accessories', palette: 'Color palette',
  expression: 'Personality and expressions', continuity: 'Continuity and exclusions', pose: 'Pose guidance',
}
export const emptyIdentity = (): IdentityFields => Object.fromEntries(
  Object.keys(identityPlaceholders).map(key => [key, ''])
) as IdentityFields
// Blank means unspecified. It must never inherit another character's
// name, age, face, hair, clothing or accessories.
export const resolveIdentity = (fields: IdentityFields): IdentityFields => Object.fromEntries(
  (Object.keys(identityPlaceholders) as IdentityKey[]).map(key => [key, String(fields[key] || '').trim()])
) as IdentityFields
export function identityBrief(fields: IdentityFields) {
  const resolved = resolveIdentity(fields)
  return (Object.keys(identityLabels) as IdentityKey[])
    .filter(key => key !== 'name' && resolved[key])
    .map(key => `${identityLabels[key]}: ${resolved[key]}`).join('\n')
}
export async function copyCharacterText(text: string) {
  if (navigator.clipboard) {
    try { await navigator.clipboard.writeText(text); return } catch { /* Try the WebView fallback. */ }
  }
  const input = document.createElement('textarea')
  input.value = text
  input.style.position = 'fixed'
  input.style.opacity = '0'
  document.body.appendChild(input)
  input.select()
  try {
    if (!document.execCommand('copy')) throw new Error('Copy failed')
  } finally { input.remove() }
}
