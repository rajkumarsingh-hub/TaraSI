import AVFoundation
import CoreVideo
import Foundation
import Vision

// Inspect decoded pixels independently of selectable subtitle streams.
func fail(_ message: String) -> Never {
    FileHandle.standardError.write(Data((message + "\n").utf8))
    exit(2)
}

struct TextHit {
    let time: Double
    let text: String
    let normalized: String
    let confidence: Float
    let box: CGRect
}

func normalize(_ text: String) -> String {
    let folded = text.folding(options: [.caseInsensitive, .diacriticInsensitive], locale: .current)
    return String(folded.unicodeScalars.filter { CharacterSet.alphanumerics.contains($0) })
}

func similarText(_ a: String, _ b: String) -> Bool {
    if a == b { return true }
    guard min(a.count, b.count) >= 6, abs(a.count - b.count) <= 1 else { return false }
    let x = Array(a), y = Array(b)
    var row = Array(0...y.count)
    for i in x.indices {
        var next = [i + 1]
        for j in y.indices {
            next.append(min(next[j] + 1, row[j + 1] + 1, row[j] + (x[i] == y[j] ? 0 : 1)))
        }
        row = next
    }
    return row[y.count] <= 1
}

func sameRegion(_ a: CGRect, _ b: CGRect) -> Bool {
    let intersection = a.intersection(b)
    let smaller = min(a.width * a.height, b.width * b.height)
    guard smaller > 0, max(a.width * a.height, b.width * b.height) <= smaller * 2.5 else { return false }
    return !intersection.isNull && intersection.width * intersection.height >= smaller * 0.3
}

guard CommandLine.arguments.count == 2 else { fail("Expected a video path") }
let asset = AVURLAsset(url: URL(fileURLWithPath: CommandLine.arguments[1]))
guard let track = asset.tracks(withMediaType: .video).first else { fail("No video track") }
do {
    let reader = try AVAssetReader(asset: asset)
    let output = AVAssetReaderTrackOutput(track: track, outputSettings: [
        kCVPixelBufferPixelFormatTypeKey as String: kCVPixelFormatType_32BGRA
    ])
    output.alwaysCopiesSampleData = false
    guard reader.canAdd(output) else { fail("Cannot read video frames") }
    reader.add(output)
    guard reader.startReading() else { fail("Cannot start video reader") }
    var count = 0
    var lastChecked = -Double.infinity
    var recent: [TextHit] = []
    while let sample = output.copyNextSampleBuffer() {
        try autoreleasepool {
            guard let buffer = CMSampleBufferGetImageBuffer(sample) else { fail("Missing frame pixels") }
            let time = CMTimeGetSeconds(CMSampleBufferGetPresentationTimeStamp(sample))
            guard time.isFinite else { fail("Invalid frame timestamp") }
            // Persistent captions need temporal confirmation, not OCR on every
            // frame. Sampling keeps high resolution scene checks bounded.
            if time - lastChecked < 1.0 / 6.0 - 0.001 { return }
            lastChecked = time
            recent.removeAll { time - $0.time > 0.8 || time < $0.time }
            let request = VNRecognizeTextRequest()
            request.recognitionLevel = .accurate
            request.minimumTextHeight = 0.012
            request.usesLanguageCorrection = false
            if #available(macOS 13.0, *) { request.automaticallyDetectsLanguage = true }
            try VNImageRequestHandler(cvPixelBuffer: buffer, options: [:]).perform([request])
            var hits: [TextHit] = []
            for observation in request.results ?? [] {
                guard let candidate = observation.topCandidates(1).first else { continue }
                let normalized = normalize(candidate.string)
                let length = normalized.count
                // Grass, fur and leaves often produce isolated low confidence glyphs.
                let minimum: Float = length >= 3 ? 0.62 : length == 2 ? 0.82 : 0.95
                guard length > 0, candidate.confidence >= minimum else { continue }
                let hit = TextHit(time: time, text: candidate.string, normalized: normalized,
                                  confidence: candidate.confidence, box: observation.boundingBox)
                let matches = recent.filter {
                    $0.time < time && similarText($0.normalized, normalized) && sameRegion($0.box, hit.box)
                }
                let times = Set(matches.map { $0.time })
                let needed = length == 1 ? 5 : 3
                let duration = length == 1 ? 0.25 : 0.12
                if times.count + 1 >= needed, let first = times.min(), time - first >= duration {
                    let result: [String: Any] = [
                        "status": "text_detected", "seconds": first, "reason": "temporal_ocr",
                        "text": candidate.string, "confidence": candidate.confidence,
                        "confirmed_frames": times.count + 1, "confirmed_seconds": time - first
                    ]
                    FileHandle.standardOutput.write(try JSONSerialization.data(withJSONObject: result))
                    exit(0)
                }
                hits.append(hit)
            }
            recent.append(contentsOf: hits)
        }
        count += 1
    }
    guard reader.status == .completed, count > 0 else { fail("Video frame inspection did not complete") }
    let data = try JSONSerialization.data(withJSONObject: ["status": "clear", "frames": count, "method": "temporal_ocr"])
    FileHandle.standardOutput.write(data)
} catch {
    fail("Video text inspection failed: \(error)")
}
