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
})
