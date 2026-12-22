// Editable defaults for the character creation form. Each field is also its placeholder.
export const identityDefaults = {
  name: 'Krish',
  scope: 'Preserve the boy shown in the supplied references. Ignore source backgrounds and decorations.',
  proportions: 'Around three years old; compact toddler build, short limbs, soft rounded silhouette and a relatively large head.',
  face: 'Soft rounded cheeks, warm medium-brown skin, small nose, expressive brows and a broad friendly smile.',
  eyes: 'Very large, round, dark-brown eyes with bright catchlights and an open, attentive expression.',
  hair: 'Dense dark brown to black tight curls, voluminous over the crown, with short curls framing the forehead and sides.',
  forehead: 'Clear forehead with no centered black dot.',
  clothing: 'Short-sleeved color-block T-shirt: navy on the character’s right, mustard yellow on his left, multicolored umbrella graphic and large ENJOY lettering. Bright red-orange shorts with turned-up hems.',
  accessories: 'Thin red-and-dark neck thread with a small gold-colored pendant, slim metallic wrist bangle and ankle bands, light gray clogs with bright blue straps and small colorful decorations.',
  palette: 'Dark curls and eyes, warm skin, navy and mustard shirt, red-orange shorts and blue footwear accents.',
  expression: 'Cheerful, curious and welcoming. Observed greeting: looks toward the viewer, smiles, waves and opens both arms. Vary expressions and poses to suit each scene.',
  continuity: 'Keep face shape, eye size and color, curl silhouette, outfit colors and graphic placement, accessories and toddler proportions consistent. Omit the forehead dot. Do not infer nationality, religion, family history or other background.',
  pose: 'Choose a natural pose based on the character’s features and scene. References establish identity, not a required pose. Show the full body for the character reference.',
}
export type IdentityKey = keyof typeof identityDefaults
export type IdentityFields = Record<IdentityKey, string>
export const identityLabels: Record<IdentityKey, string> = {
  name: 'Character name', scope: 'Reference scope', proportions: 'Age and proportions',
  face: 'Face and skin', eyes: 'Eyes', hair: 'Hair', forehead: 'Forehead',
  clothing: 'Clothing and graphics', accessories: 'Accessories', palette: 'Color palette',
  expression: 'Personality and expressions', continuity: 'Continuity and exclusions', pose: 'Pose guidance',
}
export const emptyIdentity = (): IdentityFields => Object.fromEntries(
  Object.keys(identityDefaults).map(key => [key, ''])
) as IdentityFields
export const resolveIdentity = (fields: IdentityFields): IdentityFields => Object.fromEntries(
  Object.entries(identityDefaults).map(([key, fallback]) => [key, fields[key as IdentityKey].trim() || fallback])
) as IdentityFields
export function identityBrief(fields: IdentityFields) {
  const resolved = resolveIdentity(fields)
  return (Object.keys(identityLabels) as IdentityKey[]).filter(key => key !== 'name')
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
