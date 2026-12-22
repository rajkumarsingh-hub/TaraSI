import Foundation
import Vision
import CoreImage
import ImageIO
import UniformTypeIdentifiers

func fail(_ message: String) -> Never {
    FileHandle.standardError.write(Data((message + "\n").utf8))
    exit(1)
}
guard CommandLine.arguments.count == 3 else { fail("Expected input and output PNG paths.") }
guard #available(macOS 14.0, *) else { fail("Transparent cutouts require macOS 14 or newer.") }
let input = URL(fileURLWithPath: CommandLine.arguments[1])
let output = URL(fileURLWithPath: CommandLine.arguments[2])
guard let image = CIImage(contentsOf: input, options: [.applyOrientationProperty: true]) else { fail("Cannot read source image.") }
do {
    let handler = VNImageRequestHandler(ciImage: image, options: [:])
    let request = VNGenerateForegroundInstanceMaskRequest()
    try handler.perform([request])
    guard let observation = request.results?.first, !observation.allInstances.isEmpty else {
        fail("No foreground subject was detected.")
    }
    let mask = try observation.generateScaledMaskForImage(forInstances: observation.allInstances, from: handler)
    let extent = image.extent.integral
    let clear = CIImage(color: .clear).cropped(to: extent)
    let cutout = image.applyingFilter("CIBlendWithMask", parameters: [
        kCIInputBackgroundImageKey: clear,
        kCIInputMaskImageKey: CIImage(cvPixelBuffer: mask)
    ]).cropped(to: extent)
    // Fit the subject canvas into a portrait PNG without stretching the subject.
    let width: CGFloat = 576, height: CGFloat = 1024
    let scale = min(width / extent.width, height / extent.height)
    let fitted = cutout.transformed(by: CGAffineTransform(translationX: -extent.minX, y: -extent.minY))
        .transformed(by: CGAffineTransform(scaleX: scale, y: scale))
    let centered = fitted.transformed(by: CGAffineTransform(translationX: (width - fitted.extent.width) / 2,
                                                             y: (height - fitted.extent.height) / 2))
    let context = CIContext()
    guard let cg = context.createCGImage(centered, from: CGRect(x: 0, y: 0, width: width, height: height)),
          let destination = CGImageDestinationCreateWithURL(output as CFURL, UTType.png.identifier as CFString, 1, nil)
    else { fail("Cannot create transparent PNG.") }
    CGImageDestinationAddImage(destination, cg, nil)
    guard CGImageDestinationFinalize(destination) else { fail("Cannot write transparent PNG.") }
} catch { fail("Foreground extraction failed: \(error)") }
