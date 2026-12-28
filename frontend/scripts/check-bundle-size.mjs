// Bundle-size budget check. Run after `npm run build`:
//   npm run check:bundle
// Thresholds are based on the 2026-12-26 production build with headroom:
//   JS bundle 945,379 B, CSS bundle 179,571 B, largest image 69,933 B
//   (after stylized-3d.png was resized from 3,080,211 B to 50,499 B),
//   total dist 1,598,442 B. Raise a threshold only in the same change that
//   explains the growth.
// After code-splitting the heavy screens (NewVideoPage, ImageStudio,
// VideoCharacterScreens, StoryboardStudio) the largest JS chunk is the
// 763,633 B main chunk and total JS is 948,719 B (chunk overhead), so the
// largest-JS budget is ratcheted down to 900,000 B to stop screens creeping
// back into the main chunk; the total-JS budget is unchanged.
import { readdirSync, statSync } from 'node:fs'
import { join } from 'node:path'

const distDir = new URL('../dist', import.meta.url).pathname

const budgets = [
  { label: 'largest JS file', match: /\.js$/, pick: 'largest', max: 900_000 },
  { label: 'total JS', match: /\.js$/, pick: 'total', max: 1_100_000 },
  { label: 'largest CSS file', match: /\.css$/, pick: 'largest', max: 220_000 },
  { label: 'total CSS', match: /\.css$/, pick: 'total', max: 220_000 },
  {
    label: 'largest image',
    match: /\.(png|jpe?g|webp|gif|svg)$/,
    pick: 'largest',
    max: 150_000,
  },
  { label: 'total dist', match: /.*/, pick: 'total', max: 2_000_000 },
]

function listFiles(dir) {
  let files = []
  for (const entry of readdirSync(dir, { withFileTypes: true })) {
    const path = join(dir, entry.name)
    if (entry.isDirectory()) files = files.concat(listFiles(path))
    else files.push({ name: entry.name, size: statSync(path).size })
  }
  return files
}

let files
try {
  files = listFiles(distDir)
} catch {
  console.error(
    `No dist/ directory found at ${distDir}. Run npm run build first.`,
  )
  process.exit(1)
}

let failed = false
for (const budget of budgets) {
  const matching = files.filter((file) => budget.match.test(file.name))
  const actual =
    budget.pick === 'largest'
      ? Math.max(0, ...matching.map((file) => file.size))
      : matching.reduce((sum, file) => sum + file.size, 0)
  const ok = actual <= budget.max
  if (!ok) failed = true
  console.log(
    `${ok ? 'ok  ' : 'FAIL'} ${budget.label}: ${actual.toLocaleString('en-US')} B / ${budget.max.toLocaleString('en-US')} B`,
  )
}

if (failed) {
  console.error('Bundle budget exceeded. See scripts/check-bundle-size.mjs.')
  process.exit(1)
}
