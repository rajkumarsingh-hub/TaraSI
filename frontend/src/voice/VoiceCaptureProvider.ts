export type CaptureMode = 'mic' | 'enrollment' | 'handsfree'
type CaptureRequest = { mode?: CaptureMode; discard?: boolean }
type CaptureState = { mode: CaptureMode; starting?: boolean; recording?: boolean; active?: boolean; processing?: boolean; error?: string }
type MicrophoneDetail = { constraints?: MediaStreamConstraints; resolve?: (stream: MediaStream) => void; reject?: (error: Error) => void }

/** Platform seam for microphone acquisition, recording, and hands-free VAD. */
export interface VoiceCaptureProvider {
  attach(): void
  dispose(): void
}

export class BrowserVoiceCaptureProvider implements VoiceCaptureProvider {
  private recorder: MediaRecorder | null = null
  private stream: MediaStream | null = null
  private captureMode: CaptureMode | null = null
  private generation = 0
  private discardCurrent = false
  private audioContext: AudioContext | null = null
  private analyser: AnalyserNode | null = null
  private handsFreeTimer = 0
  private handsFreeActive = false
  private handsFreeStarting = false
  private processing = false
  private voiceStartedAt = 0
  private lastVoiceAt = 0
  private attached = false
  private readonly doc: Document
  private readonly mount: HTMLElement

  constructor(mount: HTMLElement) {
    this.mount = mount
    this.doc = mount.ownerDocument
  }

  attach() {
    if (this.attached) return
    this.attached = true
    this.doc.addEventListener('tara:microphone-request', this.requestMicrophone)
    this.doc.addEventListener('tara:voice-recording-toggle', this.toggleCapture)
    this.doc.addEventListener('tara:voice-recording-stop', this.stopRequested)
    this.doc.addEventListener('tara:voice-recording-stop-all', this.stopAll)
    this.doc.addEventListener('tara:voice-recording-processing', this.processingUpdate)
    this.mount.dataset.reactVoiceTranscription = 'true'
  }

  dispose() {
    if (this.attached) {
      this.doc.removeEventListener('tara:microphone-request', this.requestMicrophone)
      this.doc.removeEventListener('tara:voice-recording-toggle', this.toggleCapture)
      this.doc.removeEventListener('tara:voice-recording-stop', this.stopRequested)
      this.doc.removeEventListener('tara:voice-recording-stop-all', this.stopAll)
      this.doc.removeEventListener('tara:voice-recording-processing', this.processingUpdate)
      this.attached = false
    }
    if (this.recorder?.state === 'recording') this.recorder.stop()
    this.stream?.getTracks().forEach(track => track.stop())
    this.doc.defaultView?.clearInterval(this.handsFreeTimer)
    if (this.audioContext) void this.audioContext.close().catch(() => {})
    this.stream = null
    this.audioContext = null
    this.analyser = null
    delete this.mount.dataset.reactVoiceTranscription
  }

  private reportState = (state: CaptureState) => {
    const EventConstructor = this.doc.defaultView?.CustomEvent || CustomEvent
    this.doc.dispatchEvent(new EventConstructor('tara:voice-recording-state', { detail: state }))
  }

  private requestStream = (constraints: MediaStreamConstraints) => new Promise<MediaStream>((resolve, reject) => {
    const EventConstructor = this.doc.defaultView?.CustomEvent || CustomEvent
    this.doc.dispatchEvent(new EventConstructor('tara:microphone-request', { detail: { constraints, resolve, reject } }))
  })

  private stopCapture = (discard = false) => {
    this.generation++
    const current = this.recorder
    this.discardCurrent = discard
    if (current?.state === 'recording') current.stop()
    else {
      const mode = this.captureMode
      this.recorder = null
      this.stream?.getTracks().forEach(track => track.stop())
      this.stream = null
      this.captureMode = null
      if (mode) this.reportState({ mode, recording: false })
    }
  }

  private stopHandsFree = (discard = true) => {
    this.handsFreeActive = false
    this.handsFreeStarting = false
    this.doc.defaultView?.clearInterval(this.handsFreeTimer)
    this.handsFreeTimer = 0
    this.stopCapture(discard)
    if (this.audioContext) void this.audioContext.close().catch(() => {})
    this.audioContext = null
    this.analyser = null
    this.reportState({ mode: 'handsfree', active: false, recording: false, processing: this.processing })
  }

  private startHandsFree = async () => {
    if (this.handsFreeActive || this.handsFreeStarting) { this.stopHandsFree(true); return }
    const currentGeneration = ++this.generation
    this.handsFreeStarting = true
    this.reportState({ mode: 'handsfree', starting: true })
    try {
      const win = this.doc.defaultView
      if (!win) throw new Error('Audio capture is unavailable in this browser.')
      const AudioContextConstructor = win.AudioContext || (win as Window & { webkitAudioContext?: typeof AudioContext }).webkitAudioContext
      if (!AudioContextConstructor) throw new Error('Audio analysis is unavailable in this browser.')
      const context = new AudioContextConstructor()
      this.audioContext = context
      await context.resume()
      const currentStream = await this.requestStream({ audio: { echoCancellation: true, noiseSuppression: true, autoGainControl: true } })
      if (currentGeneration !== this.generation) { currentStream.getTracks().forEach(track => track.stop()); void context.close(); return }
      this.stream = currentStream
      const source = context.createMediaStreamSource(currentStream)
      const analyser = context.createAnalyser()
      analyser.fftSize = 2048
      source.connect(analyser)
      this.analyser = analyser
      const samples = new Float32Array(analyser.fftSize)
      this.handsFreeStarting = false
      this.handsFreeActive = true
      this.voiceStartedAt = 0
      this.lastVoiceAt = Date.now()
      this.reportState({ mode: 'handsfree', active: true, recording: false })
      const startUtterance = () => {
        if (!this.handsFreeActive || this.processing || this.recorder || !this.stream || !win.MediaRecorder) return
        try {
          const mime = win.MediaRecorder.isTypeSupported('audio/webm;codecs=opus') ? 'audio/webm;codecs=opus' : ''
          const recorder = new win.MediaRecorder(this.stream, mime ? { mimeType: mime } : undefined)
          const chunks: Blob[] = []
          this.recorder = recorder
          this.captureMode = 'handsfree'
          recorder.ondataavailable = event => { if (event.data.size) chunks.push(event.data) }
          recorder.onstop = () => {
            if (this.recorder === recorder) this.recorder = null
            if (this.captureMode === 'handsfree') this.captureMode = null
            const discard = this.discardCurrent
            this.discardCurrent = false
            if (this.handsFreeActive) this.reportState({ mode: 'handsfree', active: true, recording: false, processing: this.processing })
            else {
              this.stream?.getTracks().forEach(track => track.stop())
              this.stream = null
            }
            if (!discard && chunks.length) this.dispatchComplete('handsfree', new Blob(chunks, { type: recorder.mimeType || 'audio/webm' }))
          }
          recorder.start()
          this.reportState({ mode: 'handsfree', active: true, recording: true })
        } catch (error) {
          if (this.recorder && this.recorder.state !== 'recording') this.recorder = null
          if (this.captureMode === 'handsfree') this.captureMode = null
          this.reportState({ mode: 'handsfree', active: true, recording: false, error: error instanceof Error ? error.message : String(error) })
        }
      }
      this.handsFreeTimer = win.setInterval(() => {
        if (!this.handsFreeActive || this.processing || !this.analyser) return
        this.analyser.getFloatTimeDomainData(samples)
        let energy = 0
        for (const sample of samples) energy += sample * sample
        const rms = Math.sqrt(energy / samples.length)
        const now = Date.now()
        if (rms > 0.022) {
          if (!this.voiceStartedAt) this.voiceStartedAt = now
          this.lastVoiceAt = now
          if (now - this.voiceStartedAt >= 100 && !this.recorder) startUtterance()
        } else if (!this.recorder && now - this.lastVoiceAt > 180) this.voiceStartedAt = 0
        if (this.recorder?.state === 'recording' && now - this.lastVoiceAt > 1150 && now - this.voiceStartedAt > 450) {
          this.reportState({ mode: 'handsfree', active: true, recording: false })
          this.recorder.stop()
          this.voiceStartedAt = 0
        }
      }, 50)
    } catch (error) {
      this.stream?.getTracks().forEach(track => track.stop())
      this.stream = null
      if (this.audioContext) void this.audioContext.close().catch(() => {})
      this.audioContext = null
      this.analyser = null
      this.handsFreeActive = false
      this.handsFreeStarting = false
      this.reportState({ mode: 'handsfree', active: false, error: error instanceof Error ? error.message : String(error) })
    }
  }

  private startCapture = async (mode: CaptureMode) => {
    if (this.recorder?.state === 'recording') { this.stopCapture(); return }
    const currentGeneration = ++this.generation
    this.captureMode = mode
    this.reportState({ mode, starting: true })
    try {
      const stream = await this.requestStream({ audio: { echoCancellation: true, noiseSuppression: true, autoGainControl: true } })
      if (currentGeneration !== this.generation) { stream.getTracks().forEach(track => track.stop()); return }
      this.stream = stream
      const win = this.doc.defaultView
      if (!win?.MediaRecorder) throw new Error('Audio recording is unavailable in this browser.')
      const mime = win.MediaRecorder.isTypeSupported('audio/webm;codecs=opus') ? 'audio/webm;codecs=opus' : ''
      const recorder = new win.MediaRecorder(stream, mime ? { mimeType: mime } : undefined)
      const chunks: Blob[] = []
      this.recorder = recorder
      recorder.ondataavailable = event => { if (event.data.size) chunks.push(event.data) }
      recorder.onstop = () => {
        if (this.recorder === recorder) this.recorder = null
        stream.getTracks().forEach(track => track.stop())
        if (this.stream === stream) this.stream = null
        const completedMode = this.captureMode || mode
        this.captureMode = null
        const discard = this.discardCurrent
        this.discardCurrent = false
        this.reportState({ mode: completedMode, recording: false, error: !discard && !chunks.length ? 'No audio was captured. Try recording again.' : '' })
        if (!discard && chunks.length) this.dispatchComplete(completedMode, new Blob(chunks, { type: recorder.mimeType || 'audio/webm' }))
      }
      recorder.start()
      this.reportState({ mode, recording: true })
    } catch (error) {
      this.stream?.getTracks().forEach(track => track.stop())
      this.stream = null
      this.recorder = null
      this.captureMode = null
      if (currentGeneration === this.generation) this.reportState({ mode, recording: false, error: error instanceof Error ? error.message : String(error) })
    }
  }

  private dispatchComplete(mode: CaptureMode, blob: Blob) {
    const EventConstructor = this.doc.defaultView?.CustomEvent || CustomEvent
    this.doc.dispatchEvent(new EventConstructor('tara:voice-recording-complete', { detail: { mode, blob } }))
  }

  private toggleCapture = (event: Event) => {
    event.stopImmediatePropagation()
    const mode = (event as CustomEvent<CaptureRequest>).detail?.mode || 'mic'
    if (mode === 'handsfree') { void this.startHandsFree(); return }
    void this.startCapture(mode)
  }

  private stopRequested = (event: Event) => {
    event.stopImmediatePropagation()
    const detail = (event as CustomEvent<CaptureRequest>).detail
    const mode = detail?.mode
    if (!mode || mode === 'handsfree') { this.stopHandsFree(Boolean(detail?.discard)); return }
    if (!mode || mode === this.captureMode) this.stopCapture(Boolean(detail?.discard))
  }

  private stopAll = () => this.stopHandsFree(true)

  private processingUpdate = (event: Event) => {
    this.processing = Boolean((event as CustomEvent<{ processing?: boolean }>).detail?.processing)
    if (this.handsFreeActive) this.reportState({ mode: 'handsfree', active: true, recording: Boolean(this.recorder), processing: this.processing })
  }

  private requestMicrophone = async (event: Event) => {
    event.stopImmediatePropagation()
    const detail = (event as CustomEvent<MicrophoneDetail>).detail
    let timer = 0
    let timedOut = false
    const request = this.doc.defaultView?.navigator.mediaDevices?.getUserMedia(detail?.constraints || { audio: true })
    if (!request) { detail?.reject?.(new Error('Microphone access is unavailable in this browser.')); return }
    request.then(stream => { if (timedOut) stream.getTracks().forEach(track => track.stop()) }).catch(() => {})
    try {
      const stream = await Promise.race([request, new Promise<never>((_, reject) => {
        timer = this.doc.defaultView!.setTimeout(() => {
          timedOut = true
          reject(new Error('Microphone access did not finish within 30 seconds. Check System Settings → Privacy & Security → Microphone, make sure Tara is allowed, then try again.'))
        }, 30000)
      })])
      detail?.resolve?.(stream)
    } catch (error) { detail?.reject?.(error instanceof Error ? error : new Error(String(error))) }
    finally { this.doc.defaultView?.clearTimeout(timer) }
  }
}
