import { readFile, writeFile } from 'node:fs/promises'
import { fileURLToPath } from 'node:url'
import { dirname, resolve } from 'node:path'

const root = resolve(dirname(fileURLToPath(import.meta.url)), '..')
const configPath = resolve(root, 'src-tauri/tauri.conf.json')
const config = JSON.parse(await readFile(configPath, 'utf8'))
const policy = [
  "default-src 'self'", "script-src 'self'",
  "style-src 'self' 'unsafe-inline'", "img-src 'self' data: blob:",
  "media-src 'self' blob: data:", "font-src 'self' data:",
  "connect-src 'self' ipc: http://ipc.localhost https://ipc.localhost",
  "frame-src 'self' blob:", "object-src 'none'", "base-uri 'self'", "form-action 'self'",
].join('; ')
config.app.security.csp = policy
config.app.security.devCsp = policy
  .replace(/script-src [^;]+/, "script-src 'self' 'unsafe-inline'")
  .replace(/connect-src [^;]+/, "$& ws://127.0.0.1:5173 ws://localhost:5173")
const contents = JSON.stringify(config, null, 2) + '\n'
if (contents !== await readFile(configPath, 'utf8')) await writeFile(configPath, contents)
