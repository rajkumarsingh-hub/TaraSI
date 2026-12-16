import { useState } from 'react'
import { invoke } from '@tauri-apps/api/core'

type Detection = {
  status: 'changed' | 'recorded' | 'unchanged' | 'unavailable'
  hardware?: {
    machine_model?: string
    chip?: string
    memory_bytes?: string
    cpu_cores?: string
    gpus?: { model?: string }[]
  }
}

export default function HardwareDetectionSettings() {
  const [busy, setBusy] = useState(false)
  const [result, setResult] = useState<Detection | null>(null)
  const [error, setError] = useState('')

  const detect = async () => {
    setBusy(true)
    setError('')
    setResult(null)
    try {
      setResult(await invoke<Detection>('detect_hardware_changes'))
    } catch {
      setError('Hardware detection could not complete. Please try again.')
    } finally {
      setBusy(false)
    }
  }

  const messages: Record<Detection['status'], string> = {
    changed: 'Hardware changes detected. Saved scene benchmarks were cleared for re-evaluation.',
    recorded: 'Hardware profile saved for future comparisons.',
    unchanged: 'No new hardware changes detected.',
    unavailable: 'Tara could not determine a complete hardware profile. Saved benchmarks were kept.',
  }
  const hardware = result?.hardware
  return <>
    <h4>Hardware detection</h4>
    <p className="settings-note">Detect changes to this Mac’s hardware and refresh the saved profile. Tara checks benchmark compatibility when needed for scene qualification.</p>
    <button className="memory-close" type="button" disabled={busy} onClick={() => void detect()}>{busy ? 'Detecting hardware…' : 'Detect hardware changes'}</button>
    <p className="settings-note" role="status" aria-live="polite">{error || (busy ? 'Reading hardware information…' : result ? messages[result.status] : '')}</p>
    {hardware && <p className="settings-note">{[hardware.machine_model, hardware.chip, hardware.memory_bytes && `${Math.round(Number(hardware.memory_bytes) / 1024 ** 3)} GB memory`, hardware.cpu_cores && `${hardware.cpu_cores} CPU cores`, ...(hardware.gpus ?? []).map(gpu => gpu.model)].filter(Boolean).join(' · ')}</p>}
  </>
}
