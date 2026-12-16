import { useCallback, useEffect, useState } from 'react'
import { invoke } from '@tauri-apps/api/core'
import { dispatchBridgeEvent } from './bridgeEvent'

type Protection = 'encrypted' | 'plaintext' | null
type Snapshot = {
  mode: Protection
  requires_choice: boolean
  encrypted_databases?: string[]
  plaintext_databases?: string[]
}
type ExportResult = { filename?: string; saved?: boolean; cancelled?: boolean }

async function readState(): Promise<Snapshot> {
  return invoke<Snapshot>('storage_protection_state')
}

function errorText(error: unknown) {
  const code = typeof error === 'string' ? error : error instanceof Error ? error.message : String(error)
  const friendly: Record<string, string> = {
    storage_mode_choice_required: 'Choose an option to continue.',
    database_key_missing_recovery_required: 'Tara could not find an encryption key for an existing database. The data was left untouched.',
    storage_transition_existing_data_conflict: 'Tara found conflicting database data and stopped without replacing it.',
    secure_credential_store_unavailable: 'macOS Keychain could not complete the request. Follow any Keychain prompt, then try again.',
    storage_transition_unavailable: 'A storage operation is still in progress. Try again shortly.',
  }
  return friendly[code] || `Tara could not change storage settings (${code}). The source data was retained.`
}

function databaseNames(ids: string[]) {
  const labels: Record<string, string> = { memory: 'Memory', video: 'Video projects', media: 'Media library' }
  return ids.map(id => labels[id] || id).join(', ')
}

function modeChangeWarning(mode: Exclude<Protection, null>, snapshot: Snapshot | null) {
  const encrypted = snapshot?.encrypted_databases || []
  const plaintext = snapshot?.plaintext_databases || []
  if (mode === 'plaintext') {
    if (!encrypted.length) {
      return 'Tara found no existing encrypted databases to unlock, so this choice should not need database Keychain passwords. Tara will store the data without database encryption. Continue?'
    }
    return `Tara found encrypted data in ${databaseNames(encrypted)}. To preserve it, Tara must unlock each listed database before making verified plaintext copies. macOS may show a Keychain prompt for each database; if it asks for authentication, enter your Mac login password in that macOS dialog and choose “Always Allow.” Tara will not ask for your password in its own UI. Continue?`
  }
  if (plaintext.length) {
    return `Tara found plaintext data in ${databaseNames(plaintext)} and will encrypt it. macOS may show a Keychain prompt for each database key; if it asks for authentication, enter your Mac login password in that macOS dialog and choose “Always Allow.” Tara will not ask for your password in its own UI. Continue?`
  }
  if (encrypted.length) {
    return `Tara found existing encrypted data in ${databaseNames(encrypted)}. When Tara opens each database, macOS may show a Keychain access prompt; if it asks for authentication, enter your Mac login password in that macOS dialog and choose “Always Allow.” Tara will not ask for your password in its own UI. Continue?`
  }
  return 'Tara found no databases to convert. Selecting encryption will not unlock existing data, but macOS may ask for Keychain access when Tara first creates the database keys. If it asks for authentication, enter your Mac login password in the macOS dialog. Continue?'
}

function ProtectionConfirmation({ mode, snapshot, onCancel, onContinue }: {
  mode: Exclude<Protection, null>
  snapshot: Snapshot | null
  onCancel: () => void
  onContinue: () => void
}) {
  return <div className="storage-protection-confirm-overlay">
    <section className="storage-protection-confirm" role="alertdialog" aria-modal="true" aria-labelledby="storageProtectionConfirmTitle">
      <h2 id="storageProtectionConfirmTitle">{mode === 'encrypted' ? 'Encrypt local databases?' : 'Store without database encryption?'}</h2>
      <p>{modeChangeWarning(mode, snapshot)}</p>
      {mode === 'plaintext' && <p className="storage-protection-risk">Plaintext database files can be read by anyone with access to your Mac account or backups.</p>}
      <div className="storage-protection-confirm-actions">
        <button type="button" onClick={onCancel}>Cancel</button>
        <button type="button" onClick={onContinue}>{mode === 'encrypted' ? 'Continue with encryption' : 'Continue without encryption'}</button>
      </div>
    </section>
  </div>
}

export function StorageProtectionGate({ mount }: { mount: HTMLElement }) {
  const [snapshot, setSnapshot] = useState<Snapshot | null>(null)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const [pendingMode, setPendingMode] = useState<Protection>(null)

  const refresh = useCallback(async () => {
    try { setSnapshot(await readState()) } catch (reason) { setError(errorText(reason)) }
  }, [])

  useEffect(() => { void refresh() }, [refresh])

  const choose = async (mode: Exclude<Protection, null>) => {
    setPendingMode(null)
    setBusy(true)
    setError('')
    try {
      await invoke('set_storage_protection', { mode })
      setPendingMode(null)
      dispatchBridgeEvent(mount.ownerDocument, 'tara:storage-protection-changed')
      mount.ownerDocument.defaultView?.location.reload()
    } catch (reason) {
      setError(errorText(reason))
      setBusy(false)
    }
  }

  if (!snapshot?.requires_choice) return null
  return <div className="storage-protection-overlay">
    <section className="storage-protection-dialog" role="dialog" aria-modal="true" aria-labelledby="storageProtectionTitle">
      <h1 id="storageProtectionTitle">Choose how Tara stores your local data</h1>
      <p>Tara keeps Memory, Video projects, and the Media library in local SQLite databases. Choose one storage mode for all three.</p>
      <div className="storage-protection-choice">
        <button type="button" disabled={busy} onClick={() => setPendingMode('encrypted')}>
          <strong>Encrypt local databases</strong>
          <span>Database files are encrypted. macOS may ask you to approve Keychain access for each database. Choose “Always Allow” to avoid repeat approvals for this Tara installation.</span>
        </button>
        <button type="button" disabled={busy} onClick={() => setPendingMode('plaintext')}>
          <strong>Store without database encryption</strong>
          <span>For databases that are already encrypted, Tara must ask macOS to unlock each existing key once so it can make verified plaintext copies. After conversion, Tara won’t use or create database keys. Files are still subject to your Mac account permissions and FileVault settings.</span>
        </button>
      </div>
      {busy && <p role="status">Setting up storage. Follow any macOS Keychain prompts.</p>}
      {error && <p role="alert">{error}</p>}
    </section>
    {pendingMode && !busy && <ProtectionConfirmation
      mode={pendingMode}
      snapshot={snapshot}
      onCancel={() => setPendingMode(null)}
      onContinue={() => void choose(pendingMode)}
    />}
  </div>
}

export default function StorageProtectionSettings({ mount }: { mount: HTMLElement }) {
  const [snapshot, setSnapshot] = useState<Snapshot | null>(null)
  const [busy, setBusy] = useState(false)
  const [status, setStatus] = useState('Loading local storage mode…')
  const [pendingMode, setPendingMode] = useState<Protection>(null)

  const refresh = useCallback(async () => {
    try {
      const next = await readState()
      setSnapshot(next)
      setStatus(next.requires_choice ? 'Choose an option to finish storage setup.' : `All three databases are ${next.mode === 'encrypted' ? 'encrypted' : 'stored without database encryption'}.`)
    } catch (error) { setStatus(errorText(error)) }
  }, [])

  useEffect(() => { void refresh() }, [refresh])

  const changeMode = async (mode: Exclude<Protection, null>) => {
    setPendingMode(null)
    setBusy(true)
    setStatus(mode === 'encrypted' ? 'Encrypting and verifying all databases… Follow any Keychain prompts.' : 'Creating and verifying plaintext copies…')
    try {
      const next = await invoke<Snapshot>('set_storage_protection', { mode })
      setSnapshot(next)
      setPendingMode(null)
      dispatchBridgeEvent(mount.ownerDocument, 'tara:storage-protection-changed')
      setStatus(`All three databases are now ${mode === 'encrypted' ? 'encrypted' : 'stored without database encryption'}.`)
    } catch (error) {
      setStatus(errorText(error))
    } finally { setBusy(false) }
  }

  const exportDatabase = async (database: 'memory' | 'video' | 'media', encrypted: boolean) => {
    setBusy(true)
    setStatus(`Preparing ${database} ${encrypted ? 'encrypted' : 'plaintext'} export…`)
    try {
      const result = await invoke<ExportResult>('export_storage_database', { database, encrypted })
      setStatus(result.cancelled ? 'Export cancelled.' : `Saved ${result.filename || `${database} export`}.`)
    } catch (error) { setStatus(errorText(error)) }
    finally { setBusy(false) }
  }

  return <div className="storage-protection-settings">
    <p className="settings-note">{snapshot?.mode === 'encrypted' ? 'Tara encrypts all three local databases and keeps their keys in macOS Keychain.' : snapshot?.mode === 'plaintext' ? 'Tara does not encrypt the database files or create database keys in Keychain.' : 'Storage setup needs your choice.'}</p>
    <p className="settings-note">Switching modes creates and verifies copies before Tara changes which files it uses. Tara retains a recovery copy after a successful switch.</p>
    <div className="storage-protection-actions">
      <button type="button" className="memory-close" disabled={busy || snapshot?.mode === 'encrypted'} onClick={() => setPendingMode('encrypted')}>Encrypt all three databases</button>
      <button type="button" className="memory-close" disabled={busy || snapshot?.mode === 'plaintext'} onClick={() => setPendingMode('plaintext')}>Store without database encryption</button>
    </div>
    {pendingMode && !busy && <ProtectionConfirmation
      mode={pendingMode}
      snapshot={snapshot}
      onCancel={() => setPendingMode(null)}
      onContinue={() => void changeMode(pendingMode)}
    />}
    <h4>Export local data</h4>
    <p className="settings-note">Choose a file format for each database. Encrypted exports use a Tara database key in macOS Keychain. If Tara is currently using plaintext storage, exporting an encrypted file creates that database key and may trigger a Keychain approval.</p>
    {(['memory', 'video', 'media'] as const).map((database) => <div className="storage-export-row" key={database}>
      <strong>{database === 'memory' ? 'Memory' : database === 'video' ? 'Video projects' : 'Media library'}</strong>
      <button type="button" disabled={busy} onClick={() => void exportDatabase(database, true)}>Export encrypted</button>
      <button type="button" disabled={busy} onClick={() => void exportDatabase(database, false)}>Export plaintext</button>
    </div>)}
    <p className="settings-note" role="status" aria-live="polite">{status}</p>
  </div>
}
