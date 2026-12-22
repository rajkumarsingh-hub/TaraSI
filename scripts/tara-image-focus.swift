import Foundation
import Vision
import ImageIO

guard CommandLine.arguments.count == 2 else { exit(1) }
let url = URL(fileURLWithPath: CommandLine.arguments[1])
guard let source = CGImageSourceCreateWithURL(url as CFURL, nil),
      let properties = CGImageSourceCopyPropertiesAtIndex(source, 0, nil) as? [CFString: Any]
else { exit(1) }
let orientation = CGImagePropertyOrientation(rawValue: (properties[kCGImagePropertyOrientation] as? UInt32) ?? 1) ?? .up
var width = (properties[kCGImagePropertyPixelWidth] as? NSNumber)?.doubleValue ?? 0
var height = (properties[kCGImagePropertyPixelHeight] as? NSNumber)?.doubleValue ?? 0
if [.left, .leftMirrored, .right, .rightMirrored].contains(orientation) { swap(&width, &height) }
guard width > 0 && height > 0 else { exit(1) }
let faces = VNDetectFaceRectanglesRequest()
let people = VNDetectHumanRectanglesRequest()
people.upperBodyOnly = false
let attention = VNGenerateAttentionBasedSaliencyImageRequest()
let handler = VNImageRequestHandler(url: url, orientation: orientation, options: [:])
try? handler.perform([faces, people, attention])
func box(_ r: CGRect) -> [String: Double] {
    ["x": r.minX, "y": 1 - r.maxY, "w": r.width, "h": r.height]
}
let result: [String: Any] = [
    "width": width, "height": height,
    "faces": (faces.results ?? []).map { box($0.boundingBox) },
    "people": (people.results ?? []).map { box($0.boundingBox) },
    "saliency": (attention.results?.first?.salientObjects ?? []).map { box($0.boundingBox) }
]
guard let data = try? JSONSerialization.data(withJSONObject: result) else { exit(1) }
FileHandle.standardOutput.write(data)
