import AppKit
import Foundation
import ImagePlayground

@MainActor
final class ImagePlaygroundRunner: NSObject, NSApplicationDelegate, ImagePlaygroundViewController.Delegate {
    private let prompt: String
    private let outputURL: URL
    private var window: NSWindow?

    init(prompt: String, outputURL: URL) {
        self.prompt = prompt
        self.outputURL = outputURL
    }

    func applicationDidFinishLaunching(_ notification: Notification) {
        guard ImagePlaygroundViewController.isAvailable else {
            fail("Apple Image Playground isn't available. Check Apple Intelligence and Image Playground settings.", code: 3)
            return
        }

        let host = NSViewController()
        host.view = NSView(frame: NSRect(x: 0, y: 0, width: 820, height: 680))
        let window = NSWindow(
            contentRect: host.view.bounds,
            styleMask: [.titled, .closable, .miniaturizable, .resizable],
            backing: .buffered,
            defer: false
        )
        window.title = "Tara · Create an image"
        window.contentViewController = host
        window.center()
        window.makeKeyAndOrderFront(nil)
        self.window = window

        let playground = ImagePlaygroundViewController()
        playground.concepts = [.text(prompt)]
        playground.delegate = self
        var options = ImagePlaygroundOptions()
        options.personalization = .disabled
        playground.options = options
        host.presentAsSheet(playground)
        NSApp.activate(ignoringOtherApps: true)
    }

    func applicationShouldTerminateAfterLastWindowClosed(_ sender: NSApplication) -> Bool { true }

    func imagePlaygroundViewController(
        _ imagePlaygroundViewController: ImagePlaygroundViewController,
        didCreateImageAt imageURL: URL
    ) {
        do {
            guard let image = NSImage(contentsOf: imageURL),
                  let tiff = image.tiffRepresentation,
                  let bitmap = NSBitmapImageRep(data: tiff) else {
                throw RunnerError.message("Image Playground returned an image Tara couldn't read.")
            }
            let type: NSBitmapImageRep.FileType = outputURL.pathExtension.lowercased() == "jpg" || outputURL.pathExtension.lowercased() == "jpeg" ? .jpeg : .png
            let properties: [NSBitmapImageRep.PropertyKey: Any] = type == .jpeg ? [.compressionFactor: 0.92] : [:]
            guard let data = bitmap.representation(using: type, properties: properties) else {
                throw RunnerError.message("Tara couldn't convert the generated image to the requested file type.")
            }
            try data.write(to: outputURL, options: .atomic)
            print("TARA_IMAGE_CREATED:\(outputURL.path)")
            imagePlaygroundViewController.dismiss(imagePlaygroundViewController)
            NSApp.terminate(nil)
        } catch {
            fail(error.localizedDescription, code: 4)
        }
    }

    func imagePlaygroundViewControllerDidCancel(_ imagePlaygroundViewController: ImagePlaygroundViewController) {
        fail("Image creation was cancelled.", code: 2)
    }

    private func fail(_ message: String, code: Int32) {
        fputs("TARA_IMAGE_ERROR:\(message)\n", stderr)
        imagePlaygroundViewControllerDidCancelPlaceholder(code: code)
    }

    private func imagePlaygroundViewControllerDidCancelPlaceholder(code: Int32) {
        NSApp.terminate(nil)
        exit(code)
    }
}

enum RunnerError: LocalizedError {
    case message(String)
    var errorDescription: String? {
        if case let .message(text) = self { return text }
        return nil
    }
}

@main
@MainActor
struct ImagePlaygroundCLI {
    static func main() {
        guard CommandLine.arguments.count == 3 else {
            fputs("Usage: create_image.swift prompt output-image-path\n", stderr)
            exit(64)
        }
        let app = NSApplication.shared
        app.setActivationPolicy(.regular)
        app.delegate = ImagePlaygroundRunner(prompt: CommandLine.arguments[1], outputURL: URL(fileURLWithPath: CommandLine.arguments[2]))
        app.run()
    }
}
