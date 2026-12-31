import { useEffect, useRef } from 'react'
import { renderStick3DFrame, type Stick3DScene } from './stick3d'

declare global {
  interface Window {
    taraStick3D?: {
      renderFrame: (spec: Stick3DScene, t: number, progress: number,
                    width?: number, height?: number) => string
    }
  }
}

// Headless render route (#/stick3d-render): exposes a deterministic
// frame renderer for Tara's webview capture and external verification.
export default function Stick3DRenderPage() {
  const canvasRef = useRef<HTMLCanvasElement>(null)
  useEffect(() => {
    window.taraStick3D = {
      renderFrame: (spec, t, progress, width = 576, height = 1024) => {
        const canvas = canvasRef.current!
        canvas.width = width
        canvas.height = height
        return renderStick3DFrame(canvas, spec, t, progress)
      },
    }
    const canvas = canvasRef.current!
    renderStick3DFrame(canvas, {
      narration: 'Asha walks to the market with her basket.',
      action: 'carry', expression: 'happy', place: 'market',
      prop: 'basket', weather: 'sun', captions: true,
    }, 1.2, 0.4)
  }, [])
  return <main>
    <h1>Stick 3D render</h1>
    <canvas ref={canvasRef} width={576} height={1024}
            style={{ width: 288, height: 512 }} />
  </main>
}
