import { defineConfig } from 'vitest/config'

export default defineConfig({
  root: '..',
  test: {
    environment: 'jsdom',
    include: ['frontend/tests/react/**/*.test.tsx'],
    restoreMocks: true,
    clearMocks: true,
    coverage: {
      provider: 'v8',
      reporter: ['text', 'html'],
      include: ['frontend/src/**/*.{ts,tsx}'],
      exclude: ['frontend/src/main.tsx'],
      thresholds: {
        'frontend/src/ConnectionStatus.tsx': { lines: 90 },
        'frontend/src/ConversationList.tsx': { lines: 75 },
        'frontend/src/VideoStudioTabs.tsx': { lines: 70 },
        'frontend/src/VideoSidebarNav.tsx': { lines: 90 },
        'frontend/src/VideoMediaGroup.tsx': { lines: 90 },
        'frontend/src/VideoCharacterGallery.tsx': { lines: 70 },
        'frontend/src/VideoCharacterScreens.tsx': { lines: 80 },
        'frontend/src/VideoStudioBin.tsx': { lines: 70 },
        'frontend/src/VideoProjectCancel.tsx': { lines: 75 },
        'frontend/src/VideoProjectGenerate.tsx': { lines: 85 },
        'frontend/src/VideoProjectDeleteConfirmation.tsx': { lines: 90 },
        'frontend/src/VideoProjectsList.tsx': { lines: 90 },
      },
    },
  },
})
