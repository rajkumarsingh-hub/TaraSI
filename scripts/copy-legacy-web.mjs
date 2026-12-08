import { cp, mkdir, readFile, writeFile } from 'node:fs/promises'
import { fileURLToPath } from 'node:url'
import { dirname, resolve } from 'node:path'

const root = resolve(dirname(fileURLToPath(import.meta.url)), '..')
const source = resolve(root, 'tara/web')
const target = resolve(root, 'frontend/public')
await mkdir(resolve(target, 'legacy'), { recursive: true })
const htmlPath = resolve(target, 'legacy/index.html')
await cp(resolve(source, 'index.html'), htmlPath)
let html = await readFile(htmlPath, 'utf8')
html = html.replace('<head>', '<head>\n  <script src="/legacy-api-bridge.js"></script>')
await writeFile(htmlPath, html)
await cp(resolve(root, 'scripts/legacy-api-bridge.js'), resolve(target, 'legacy-api-bridge.js'))
for (const name of ['video-projects.js', 'studio-library.js', 'tara-logo.svg', 'tara-logo.png']) {
  await cp(resolve(source, name), resolve(target, name))
}
