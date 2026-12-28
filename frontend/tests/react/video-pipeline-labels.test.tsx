import { existsSync, readFileSync } from 'node:fs'
import { join } from 'node:path'
import { render, screen } from '@testing-library/react'
import { describe, expect, it, vi } from 'vitest'
import VideoGenerationPipeline from '../../src/VideoGenerationPipeline'

const cssPath = [
  join(process.cwd(), 'src/workspace.css'),
  join(process.cwd(), 'frontend/src/workspace.css'),
].find(path => existsSync(path)) as string
const workspaceCss = readFileSync(cssPath, 'utf8')

// Regression: legacy `.cat-scene-pipeline li { display:flex }` rules
// overrode the shared serpentine step grid in New Video, putting each
// stage label beside its node with the flowing wire/progress line
// striking through the text. The label must stay in its own row
// below the node/wire row, in every panel embedding the pipeline.
describe('video generation pipeline stage labels', () => {
  it('keeps the step a node-row/label-row grid with the label below the wire', () => {
    expect(workspaceCss).toContain(
      '.video-generation-pipeline .video-generation-step { position:relative; display:grid;',
    )
    expect(workspaceCss).toContain('grid-template-rows:24px minmax(30px,auto)')
    expect(workspaceCss).toMatch(
      /\.video-generation-step-label \{[^}]*grid-row:2;[^}]*overflow-wrap:break-word;/,
    )
    expect(workspaceCss).toMatch(
      /\.video-generation-flow-node \{[^}]*grid-row:1;/,
    )
  })

  it('has no generic panel li rule that can override the step grid', () => {
    expect(workspaceCss).not.toMatch(/\.cat-scene-pipeline (ol|li)\b/)
  })

  it('shows only applicable stages, omitting skipped conditional stages', () => {
    vi.stubGlobal(
      'ResizeObserver',
      class {
        observe() {}
        disconnect() {}
      },
    )
    render(
      <VideoGenerationPipeline
        progress="Working"
        progressPercent={20}
        unifiedSteps={[
          { id: 'planning', label: 'Plan Story', status: 'complete' },
          { id: 'lipdub', label: 'LipDub Refinement', status: 'skipped' },
          { id: 'images', label: 'Scene Images', status: 'active' },
          { id: 'sound', label: 'Mix Audio', status: 'skipped' },
        ]}
      />,
    )
    expect(screen.getByText('Plan Story')).toBeTruthy()
    expect(screen.getByText(/Scene Images/)).toBeTruthy()
    expect(screen.queryByText(/LipDub Refinement/)).toBeNull()
    expect(screen.queryByText(/Mix Audio/)).toBeNull()
    vi.unstubAllGlobals()
  })
})
