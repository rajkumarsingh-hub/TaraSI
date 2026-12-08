import react from '@vitejs/plugin-react'
import { defineConfig } from 'vite'

// https://vite.dev/config/
export default defineConfig({
  plugins: [react()],
  server: {
    proxy: Object.fromEntries(
      ['/legacy', '/api', '/video-projects.js', '/studio-library.js', '/tara-logo.svg', '/tara-logo.png'].map((path) => [
        path,
        'http://127.0.0.1:8765',
      ]),
    ),
  },
})
