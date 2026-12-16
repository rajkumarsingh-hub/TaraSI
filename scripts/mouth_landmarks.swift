import AVFoundation
import Foundation
import Vision

guard CommandLine.arguments.count == 2 else { exit(2) }
let asset = AVURLAsset(url: URL(fileURLWithPath: CommandLine.arguments[1]))
let duration = CMTimeGetSeconds(asset.duration)
guard duration.isFinite, duration > 0, duration <= 35 else { exit(3) }
let generator = AVAssetImageGenerator(asset: asset)
generator.appliesPreferredTrackTransform = true
generator.maximumSize = CGSize(width: 640, height: 640)
generator.requestedTimeToleranceBefore = .zero
generator.requestedTimeToleranceAfter = .zero
var samples: [[String: Any]] = []
for index in 0..<Int(ceil(duration * 8)) {
    let seconds = Double(index) / 8
    let time = CMTime(seconds: seconds, preferredTimescale: 600)
    var sample: [String: Any] = ["time": seconds, "mouth": NSNull(), "faces": 0]
    if let image = try? generator.copyCGImage(at: time, actualTime: nil) {
        let request = VNDetectFaceLandmarksRequest()
        let handler = VNImageRequestHandler(cgImage: image, options: [:])
        if (try? handler.perform([request])) != nil, let faces = request.results {
            sample["faces"] = faces.count
            if let face = faces.max(by: { $0.boundingBox.width * $0.boundingBox.height < $1.boundingBox.width * $1.boundingBox.height }),
               let points = face.landmarks?.outerLips?.normalizedPoints, !points.isEmpty {
                let ys = points.map { Double($0.y) }
                if let high = ys.max(), let low = ys.min() { sample["mouth"] = high - low }
            }
        }
    }
    samples.append(sample)
}
if let data = try? JSONSerialization.data(withJSONObject: samples) {
    FileHandle.standardOutput.write(data)
} else { exit(4) }
