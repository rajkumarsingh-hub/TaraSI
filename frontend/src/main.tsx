import './tauriBridge'
import { createRoot } from 'react-dom/client'
import { lazy, Suspense } from 'react'
import './index.css'
import App from './App.tsx'
import ErrorBoundary from './ErrorBoundary.tsx'

// three.js loads only on the headless stick-3D render route.
const Stick3DRenderPage = lazy(() => import('./Stick3DRenderPage.tsx'))

createRoot(document.getElementById('root')!).render(
  <ErrorBoundary label="Tara">
    {window.location.hash.startsWith('#/stick3d-render')
      ? <Suspense fallback={null}><Stick3DRenderPage /></Suspense>
      : <App />}
  </ErrorBoundary>,
)
