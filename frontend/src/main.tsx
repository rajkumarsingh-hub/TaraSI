import './tauriBridge'
import { createRoot } from 'react-dom/client'
import './index.css'
import App from './App.tsx'
import ErrorBoundary from './ErrorBoundary.tsx'

// Top-level boundary: individual workspace views have their own boundaries
// (see WorkspacePortals), so this only catches failures in the app shell
// itself and offers a retry instead of a blank window.
createRoot(document.getElementById('root')!).render(
  <ErrorBoundary label="Tara">
    <App />
  </ErrorBoundary>,
)
