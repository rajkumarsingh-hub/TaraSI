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
      // Coverage thresholds below cover the migrated, unit-testable
      // components. The excluded monoliths are integration surfaces
      // (forest-of-roots mounting, DOM controllers, the 1,700-line video
      // page): line thresholds there would be noise until they are split
      // into testable units, at which point each extracted unit should get
      // its own threshold and the exclusion should shrink. Excluding them
      // from the report keeps the remaining percentages honest rather than
      // diluting them with untested-by-design code. See README.
      exclude: [
        'frontend/src/main.tsx',
        'frontend/src/App.tsx',
        'frontend/src/workspaceController.ts',
        'frontend/src/videoProjectController.ts',
        'frontend/src/NewVideoPage.tsx',
        'frontend/src/WorkspaceMarkup.tsx',
        'frontend/src/tauriBridge.ts',
      ],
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
        'frontend/src/ErrorBoundary.tsx': { lines: 90 },
        'frontend/src/StateViews.tsx': { lines: 90 },
      },
    },
  },
})
