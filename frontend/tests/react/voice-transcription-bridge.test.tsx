import { act, cleanup, render } from '@testing-library/react'
import { afterEach, describe, expect, it, vi } from 'vitest'
import VoiceTranscriptionBridge from '../../src/VoiceTranscriptionBridge'

afterEach(() => { cleanup(); vi.useRealTimers(); vi.unstubAllGlobals() })

function setup() {
  vi.useFakeTimers()
  const track = { stop: vi.fn() }
  const stream = { getTracks: () => [track] } as unknown as MediaStream
  let level = 0
  class FakeAudioContext {
    resume = vi.fn(async () => {})
    close = vi.fn(async () => {})
    createMediaStreamSource() { return { connect() {} } }
    createAnalyser() {
      return { fftSize: 0, getFloatTimeDomainData(samples: Float32Array) { samples.fill(level) } }
    }
  }
  let failStart = false
  class FakeMediaRecorder {
    static isTypeSupported() { return true }
    state = 'inactive'
    mimeType = 'audio/webm'
    ondataavailable: ((event: { data: Blob }) => void) | null = null
    onstop: (() => void) | null = null
    constructor(_stream: MediaStream, _options?: MediaRecorderOptions) {}
    start() {
      if (failStart) { failStart = false; throw new Error('recorder failed') }
      this.state = 'recording'
    }
    stop() {
      this.state = 'inactive'
      this.ondataavailable?.({ data: new Blob(['audio'], { type: 'audio/webm' }) })
      this.onstop?.()
    }
  }
  Object.defineProperty(window, 'AudioContext', { configurable: true, value: FakeAudioContext })
  Object.defineProperty(window, 'MediaRecorder', { configurable: true, value: FakeMediaRecorder })
  Object.defineProperty(navigator, 'mediaDevices', { configurable: true, value: { getUserMedia: vi.fn(async () => stream) } })
  const mount = document.createElement('div')
  render(<VoiceTranscriptionBridge mount={mount} />)
  return { mount, track, setLevel: (value: number) => { level = value }, failNextStart: () => { failStart = true } }
}

describe('voice transcription bridge capture lifecycle', () => {
  it('stops the microphone tracks when hands-free capture is stopped during an utterance', async () => {
    const { mount, track, setLevel } = setup()
    const completed = vi.fn()
    document.addEventListener('tara:voice-recording-complete', completed)
    act(() => document.dispatchEvent(new CustomEvent('tara:voice-recording-toggle', { detail: { mode: 'handsfree' } })))
    await act(async () => { await Promise.resolve(); await Promise.resolve() })
    setLevel(0.05)
    await act(async () => { await vi.advanceTimersByTimeAsync(200) })
    act(() => document.dispatchEvent(new CustomEvent('tara:voice-recording-stop-all')))
    expect(track.stop).toHaveBeenCalledOnce()
    expect(completed).not.toHaveBeenCalled()
    document.removeEventListener('tara:voice-recording-complete', completed)
  })

  it('clears a failed hands-free recorder so the next utterance can record', async () => {
    const { mount, failNextStart, setLevel } = setup()
    const completed = vi.fn()
    document.addEventListener('tara:voice-recording-complete', completed)
    act(() => document.dispatchEvent(new CustomEvent('tara:voice-recording-toggle', { detail: { mode: 'handsfree' } })))
    await act(async () => { await Promise.resolve(); await Promise.resolve() })
    failNextStart()
    setLevel(0.05)
    await act(async () => { await vi.advanceTimersByTimeAsync(200) })
    await act(async () => { await vi.advanceTimersByTimeAsync(150) })
    setLevel(0)
    await act(async () => { await vi.advanceTimersByTimeAsync(1300) })
    expect(completed).toHaveBeenCalledOnce()
    act(() => document.dispatchEvent(new CustomEvent('tara:voice-recording-stop-all')))
    document.removeEventListener('tara:voice-recording-complete', completed)
  })

  it('forwards transcription requests to the local API and resolves the transcript', async () => {
    const { mount } = setup()
    const fetchMock = vi.fn().mockResolvedValue({ ok: true, json: async () => ({ transcript: 'hello Tara', user_id: 'profile-1' }) })
    vi.stubGlobal('fetch', fetchMock)
    const resolve = vi.fn()
    const reject = vi.fn()
    act(() => document.dispatchEvent(new CustomEvent('tara:voice-transcription-request', { detail: { blob: new Blob(['audio'], { type: 'audio/webm' }), resolve, reject } })))
    await act(async () => { await Promise.resolve(); await Promise.resolve() })
    expect(fetchMock).toHaveBeenCalledWith('/api/transcribe', expect.objectContaining({ method: 'POST', headers: { 'Content-Type': 'audio/webm' } }))
    expect(resolve).toHaveBeenCalledWith({ transcript: 'hello Tara', user_id: 'profile-1' })
    expect(reject).not.toHaveBeenCalled()
    expect(mount.dataset.reactVoiceTranscription).toBe('true')
  })

  it('uses an injected speech transport provider', async () => {
    const mount = document.createElement('div')
    const request = vi.fn().mockResolvedValue({ ok: true, json: async () => ({ transcript: 'provider transcript' }) })
    render(<VoiceTranscriptionBridge mount={mount} speechProvider={{ request }} />)
    const resolve = vi.fn()
    act(() => document.dispatchEvent(new CustomEvent('tara:voice-transcription-request', {
      detail: { blob: new Blob(['audio'], { type: 'audio/webm' }), resolve },
    })))
    await act(async () => { await Promise.resolve(); await Promise.resolve() })
    expect(request).toHaveBeenCalledWith('/api/transcribe', expect.objectContaining({ method: 'POST' }))
    expect(resolve).toHaveBeenCalledWith({ transcript: 'provider transcript' })
  })

  it('attaches and disposes an injected capture provider', () => {
    const mount = document.createElement('div')
    const captureProvider = { attach: vi.fn(), dispose: vi.fn() }
    const view = render(<VoiceTranscriptionBridge mount={mount} captureProvider={captureProvider} />)
    expect(captureProvider.attach).toHaveBeenCalledOnce()
    view.unmount()
    expect(captureProvider.dispose).toHaveBeenCalledOnce()
  })

  it('records a voice typing clip and releases its microphone track when stopped', async () => {
    const { track } = setup()
    const completed = vi.fn()
    document.addEventListener('tara:voice-recording-complete', completed)
    act(() => document.dispatchEvent(new CustomEvent('tara:voice-recording-toggle', { detail: { mode: 'mic' } })))
    await act(async () => { await Promise.resolve(); await Promise.resolve() })
    act(() => document.dispatchEvent(new CustomEvent('tara:voice-recording-stop', { detail: { mode: 'mic' } })))
    expect(track.stop).toHaveBeenCalledOnce()
    expect(completed).toHaveBeenCalledOnce()
    expect(completed.mock.calls[0][0].detail).toMatchObject({ mode: 'mic', blob: expect.any(Blob) })
    document.removeEventListener('tara:voice-recording-complete', completed)
  })

  it('submits voice turns with conversation routing and hands-free metadata', async () => {
    setup()
    const fetchMock = vi.fn().mockResolvedValue({ ok: true, json: async () => ({ job_id: 'job-1' }) })
    vi.stubGlobal('fetch', fetchMock)
    const resolve = vi.fn()
    act(() => document.dispatchEvent(new CustomEvent('tara:voice-turn-request', { detail: { kind: 'voice', blob: new Blob(['audio']), conversationId: 'chat/one', handsFree: true, resolve } })))
    await act(async () => { await Promise.resolve(); await Promise.resolve() })
    expect(fetchMock).toHaveBeenCalledWith('/api/voice?conversation_id=chat%2Fone', expect.objectContaining({
      method: 'POST',
      headers: { 'Content-Type': 'audio/webm', 'X-Tara-Hands-Free': 'true' },
    }))
    expect(resolve).toHaveBeenCalledWith({ job_id: 'job-1', _responseOk: true, _responseError: '' })
  })

  it('routes voice interruptions with the selected job and conversation IDs', async () => {
    setup()
    const fetchMock = vi.fn().mockResolvedValue({ ok: true, json: async () => ({ interrupted: true }) })
    vi.stubGlobal('fetch', fetchMock)
    const resolve = vi.fn()
    act(() => document.dispatchEvent(new CustomEvent('tara:voice-turn-request', {
      detail: { kind: 'interrupt', blob: new Blob(['audio']), jobId: 'job/one', conversationId: 'chat/one', handsFree: true, resolve },
    })))
    await act(async () => { await Promise.resolve(); await Promise.resolve() })
    expect(fetchMock).toHaveBeenCalledWith('/api/interrupt-voice?job_id=job%2Fone&conversation_id=chat%2Fone', expect.objectContaining({
      method: 'POST',
      headers: { 'Content-Type': 'audio/webm', 'X-Tara-Hands-Free': 'true' },
    }))
    expect(resolve).toHaveBeenCalledWith({ interrupted: true, _responseOk: true, _responseError: '' })
  })
})
