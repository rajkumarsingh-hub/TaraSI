import { useEffect } from 'react'

type Result = { transcript: string; user_id?: string }
type RequestDetail = { blob?: Blob; resolve?: (result: Result) => void; reject?: (error: Error) => void }
type MicrophoneDetail = { constraints?: MediaStreamConstraints; resolve?: (stream: MediaStream) => void; reject?: (error: Error) => void }
type VoiceTurnDetail = { kind?: 'voice' | 'interrupt' | 'enrollment'; blob?: Blob; jobId?: string; conversationId?: string; handsFree?: boolean; profileId?: string; language?: string; token?: string; resolve?: (result: Record<string, unknown>) => void; reject?: (error: Error) => void }
type CaptureMode = 'mic' | 'enrollment' | 'handsfree'
type CaptureRequest = { mode?: CaptureMode }
type CaptureState = { mode: CaptureMode; starting?: boolean; recording?: boolean; active?: boolean; processing?: boolean; error?: string }

export default function VoiceTranscriptionBridge({ mount }: { mount: HTMLElement }) {
  useEffect(() => {
    let recorder: MediaRecorder | null = null
    let stream: MediaStream | null = null
    let captureMode: CaptureMode | null = null
    let generation = 0
    let discardCurrent = false
    let audioContext: AudioContext | null = null
    let analyser: AnalyserNode | null = null
    let handsFreeTimer = 0
    let handsFreeActive = false
    let handsFreeStarting = false
    let processing = false
    let voiceStartedAt = 0
    let lastVoiceAt = 0
    const reportState = (state: CaptureState) => mount.ownerDocument.dispatchEvent(new (mount.ownerDocument.defaultView?.CustomEvent || CustomEvent)('tara:voice-recording-state', { detail: state }))
    const requestStream = (constraints: MediaStreamConstraints) => new Promise<MediaStream>((resolve, reject) => {
      mount.ownerDocument.dispatchEvent(new (mount.ownerDocument.defaultView?.CustomEvent || CustomEvent)('tara:microphone-request', { detail: { constraints, resolve, reject } }))
    })
    const stopCapture = (discard = false) => {
      generation++
      const current = recorder
      discardCurrent = discard
      if (current?.state === 'recording') current.stop()
      else {
        const mode = captureMode
        recorder = null
        stream?.getTracks().forEach(track => track.stop())
        stream = null
        captureMode = null
        if (mode) reportState({ mode, recording: false })
      }
    }
    const stopHandsFree = (discard = true) => {
      handsFreeActive = false
      handsFreeStarting = false
      mount.ownerDocument.defaultView?.clearInterval(handsFreeTimer)
      handsFreeTimer = 0
      stopCapture(discard)
      if (audioContext) void audioContext.close().catch(() => {})
      audioContext = null; analyser = null
      reportState({ mode: 'handsfree', active: false, recording: false, processing })
    }
    const startHandsFree = async () => {
      if (handsFreeActive || handsFreeStarting) { stopHandsFree(true); return }
      const currentGeneration = ++generation
      handsFreeStarting = true
      reportState({ mode: 'handsfree', starting: true })
      try {
        const win = mount.ownerDocument.defaultView
        if (!win) throw new Error('Audio capture is unavailable in this browser.')
        const AudioContextConstructor = win.AudioContext || (win as Window & { webkitAudioContext?: typeof AudioContext }).webkitAudioContext
        if (!AudioContextConstructor) throw new Error('Audio analysis is unavailable in this browser.')
        const context = new AudioContextConstructor()
        audioContext = context
        await context.resume()
        const currentStream = await requestStream({ audio: { echoCancellation: true, noiseSuppression: true, autoGainControl: true } })
        if (currentGeneration !== generation) { currentStream.getTracks().forEach(track => track.stop()); void context.close(); return }
        stream = currentStream
        audioContext = context
        const source = context.createMediaStreamSource(currentStream)
        const currentAnalyser = context.createAnalyser()
        currentAnalyser.fftSize = 2048
        source.connect(currentAnalyser)
        analyser = currentAnalyser
        const samples = new Float32Array(currentAnalyser.fftSize)
        handsFreeStarting = false
        handsFreeActive = true
        voiceStartedAt = 0
        lastVoiceAt = Date.now()
        reportState({ mode: 'handsfree', active: true, recording: false })
        const startUtterance = () => {
          if (!handsFreeActive || processing || recorder || !stream || !win.MediaRecorder) return
          try {
            const mime = win.MediaRecorder.isTypeSupported('audio/webm;codecs=opus') ? 'audio/webm;codecs=opus' : ''
            const current = new win.MediaRecorder(stream, mime ? { mimeType: mime } : undefined)
            const chunks: Blob[] = []
            recorder = current
            captureMode = 'handsfree'
            current.ondataavailable = event => { if (event.data.size) chunks.push(event.data) }
            current.onstop = () => {
              if (recorder === current) recorder = null
              if (captureMode === 'handsfree') captureMode = null
              const discard = discardCurrent
              discardCurrent = false
              if (handsFreeActive) reportState({ mode: 'handsfree', active: true, recording: false, processing })
              else {
                stream?.getTracks().forEach(track => track.stop())
                stream = null
              }
              if (!discard && chunks.length) mount.ownerDocument.dispatchEvent(new (mount.ownerDocument.defaultView?.CustomEvent || CustomEvent)('tara:voice-recording-complete', { detail: { mode: 'handsfree', blob: new Blob(chunks, { type: current.mimeType || 'audio/webm' }) } }))
            }
            current.start()
            reportState({ mode: 'handsfree', active: true, recording: true })
          } catch (error) {
            if (recorder && recorder.state !== 'recording') recorder = null
            if (captureMode === 'handsfree') captureMode = null
            reportState({ mode: 'handsfree', active: true, recording: false, error: error instanceof Error ? error.message : String(error) })
          }
        }
        handsFreeTimer = win.setInterval(() => {
          if (!handsFreeActive || processing || !analyser) return
          analyser.getFloatTimeDomainData(samples)
          let energy = 0
          for (const sample of samples) energy += sample * sample
          const rms = Math.sqrt(energy / samples.length)
          const now = Date.now()
          if (rms > 0.022) {
            if (!voiceStartedAt) voiceStartedAt = now
            lastVoiceAt = now
            if (now - voiceStartedAt >= 100 && !recorder) startUtterance()
          } else if (!recorder && now - lastVoiceAt > 180) voiceStartedAt = 0
          if (recorder?.state === 'recording' && now - lastVoiceAt > 1150 && now - voiceStartedAt > 450) {
            reportState({ mode: 'handsfree', active: true, recording: false })
            recorder.stop()
            voiceStartedAt = 0
          }
        }, 50)
      } catch (error) {
        if (stream) stream.getTracks().forEach(track => track.stop())
        stream = null
        if (audioContext) void audioContext.close().catch(() => {})
        audioContext = null; analyser = null; handsFreeActive = false; handsFreeStarting = false
        reportState({ mode: 'handsfree', active: false, error: error instanceof Error ? error.message : String(error) })
      }
    }
    const startCapture = async (mode: CaptureMode) => {
      if (recorder?.state === 'recording') { stopCapture(); return }
      const currentGeneration = ++generation
      captureMode = mode
      reportState({ mode, starting: true })
      try {
        const currentStream = await requestStream({ audio: { echoCancellation: true, noiseSuppression: true, autoGainControl: true } })
        if (currentGeneration !== generation) { currentStream.getTracks().forEach(track => track.stop()); return }
        stream = currentStream
        const win = mount.ownerDocument.defaultView
        if (!win?.MediaRecorder) throw new Error('Audio recording is unavailable in this browser.')
        const mime = win.MediaRecorder.isTypeSupported('audio/webm;codecs=opus') ? 'audio/webm;codecs=opus' : ''
        const current = new win.MediaRecorder(currentStream, mime ? { mimeType: mime } : undefined)
        const chunks: Blob[] = []
        recorder = current
        current.ondataavailable = event => { if (event.data.size) chunks.push(event.data) }
        current.onstop = () => {
          if (recorder === current) recorder = null
          currentStream.getTracks().forEach(track => track.stop())
          if (stream === currentStream) stream = null
          const completedMode = captureMode || mode
          captureMode = null
          const discard = discardCurrent
          discardCurrent = false
          reportState({ mode: completedMode, recording: false, error: !discard && !chunks.length ? 'No audio was captured. Try recording again.' : '' })
          if (!discard && chunks.length) mount.ownerDocument.dispatchEvent(new (mount.ownerDocument.defaultView?.CustomEvent || CustomEvent)('tara:voice-recording-complete', { detail: { mode: completedMode, blob: new Blob(chunks, { type: current.mimeType || 'audio/webm' }) } }))
        }
        current.start()
        reportState({ mode, recording: true })
      } catch (error) {
        if (stream) stream.getTracks().forEach(track => track.stop())
        stream = null; recorder = null; captureMode = null
        if (currentGeneration === generation) reportState({ mode, recording: false, error: error instanceof Error ? error.message : String(error) })
      }
    }
    const toggleCapture = (event: Event) => {
      event.stopImmediatePropagation()
      const mode = (event as CustomEvent<CaptureRequest>).detail?.mode || 'mic'
      if (mode === 'handsfree') { void startHandsFree(); return }
      void startCapture(mode)
    }
    const stopRequested = (event: Event) => {
      event.stopImmediatePropagation()
      const mode = (event as CustomEvent<CaptureRequest>).detail?.mode
      if (!mode || mode === 'handsfree') { stopHandsFree(Boolean((event as CustomEvent<CaptureRequest & { discard?: boolean }>).detail?.discard)); return }
      if (!mode || mode === captureMode) stopCapture(Boolean((event as CustomEvent<CaptureRequest & { discard?: boolean }>).detail?.discard))
    }
    const stopAll = () => stopHandsFree(true)
    const processingUpdate = (event: Event) => {
      processing = Boolean((event as CustomEvent<{ processing?: boolean }>).detail?.processing)
      if (handsFreeActive) reportState({ mode: 'handsfree', active: true, recording: Boolean(recorder), processing })
    }
    const requestMicrophone = async (event: Event) => {
      event.stopImmediatePropagation()
      const detail = (event as CustomEvent<MicrophoneDetail>).detail
      let timer = 0
      let timedOut = false
      const request = mount.ownerDocument.defaultView?.navigator.mediaDevices?.getUserMedia(detail?.constraints || { audio: true })
      if (!request) { detail?.reject?.(new Error('Microphone access is unavailable in this browser.')); return }
      request.then(stream => { if (timedOut) stream.getTracks().forEach(track => track.stop()) }).catch(() => {})
      try {
        const stream = await Promise.race([request, new Promise<never>((_, reject) => {
          timer = mount.ownerDocument.defaultView!.setTimeout(() => {
            timedOut = true
            reject(new Error('Microphone access did not finish within 30 seconds. Check System Settings → Privacy & Security → Microphone, make sure Tara is allowed, then try again.'))
          }, 30000)
        })])
        detail?.resolve?.(stream)
      } catch (error) { detail?.reject?.(error instanceof Error ? error : new Error(String(error))) }
      finally { mount.ownerDocument.defaultView?.clearTimeout(timer) }
    }
    const transcribe = async (event: Event) => {
      event.stopImmediatePropagation()
      const detail = (event as CustomEvent<RequestDetail>).detail
      if (!detail?.blob) { detail?.reject?.(new Error('No voice recording was provided.')); return }
      try {
        const response = await fetch('/api/transcribe', { method: 'POST', headers: { 'Content-Type': detail.blob.type || 'audio/webm' }, body: detail.blob })
        const result = await response.json()
        if (!response.ok) throw new Error(result.error || 'Transcription failed.')
        detail.resolve?.(result)
      } catch (error) {
        detail.reject?.(error instanceof Error ? error : new Error(String(error)))
      }
    }
    const submitVoiceTurn = async (event: Event) => {
      event.stopImmediatePropagation()
      const detail = (event as CustomEvent<VoiceTurnDetail>).detail
      if (!detail?.blob) { detail?.reject?.(new Error('No voice recording was provided.')); return }
      const url = detail.kind === 'enrollment'
        ? `/api/voice/enrollment/sample?profile_id=${encodeURIComponent(detail.profileId || '')}&language=${encodeURIComponent(detail.language || '')}&token=${encodeURIComponent(detail.token || '')}`
        : detail.kind === 'interrupt'
        ? `/api/interrupt-voice?job_id=${encodeURIComponent(detail.jobId || '')}&conversation_id=${encodeURIComponent(detail.conversationId || '')}`
        : `/api/voice?conversation_id=${encodeURIComponent(detail.conversationId || '')}`
      try {
        const response = await fetch(url, { method: 'POST', headers: { 'Content-Type': detail.blob.type || 'audio/webm', ...(detail.kind === 'enrollment' ? {} : { 'X-Tara-Hands-Free': String(Boolean(detail.handsFree)) }) }, body: detail.blob })
        const result = await response.json()
        detail.resolve?.({ ...result, _responseOk: response.ok, _responseError: result.error || '' })
      } catch (error) { detail.reject?.(error instanceof Error ? error : new Error(String(error))) }
    }
    mount.ownerDocument.addEventListener('tara:microphone-request', requestMicrophone)
    mount.ownerDocument.addEventListener('tara:voice-recording-toggle', toggleCapture)
    mount.ownerDocument.addEventListener('tara:voice-recording-stop', stopRequested)
    mount.ownerDocument.addEventListener('tara:voice-recording-stop-all', stopAll)
    mount.ownerDocument.addEventListener('tara:voice-recording-processing', processingUpdate)
    mount.ownerDocument.addEventListener('tara:voice-transcription-request', transcribe)
    mount.ownerDocument.addEventListener('tara:voice-turn-request', submitVoiceTurn)
    mount.dataset.reactVoiceTranscription = 'true'
    return () => {
      mount.ownerDocument.removeEventListener('tara:voice-transcription-request', transcribe)
      mount.ownerDocument.removeEventListener('tara:voice-turn-request', submitVoiceTurn)
      mount.ownerDocument.removeEventListener('tara:microphone-request', requestMicrophone)
      mount.ownerDocument.removeEventListener('tara:voice-recording-toggle', toggleCapture)
      mount.ownerDocument.removeEventListener('tara:voice-recording-stop', stopRequested)
      mount.ownerDocument.removeEventListener('tara:voice-recording-stop-all', stopAll)
      mount.ownerDocument.removeEventListener('tara:voice-recording-processing', processingUpdate)
      if (recorder?.state === 'recording') recorder.stop()
      stream?.getTracks().forEach(track => track.stop())
      mount.ownerDocument.defaultView?.clearInterval(handsFreeTimer)
      if (audioContext) void audioContext.close().catch(() => {})
      delete mount.dataset.reactVoiceTranscription
    }
  }, [mount])
  return null
}
