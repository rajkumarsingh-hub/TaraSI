import Dispatch
import Foundation
import Speech

let arguments = CommandLine.arguments
guard arguments.count >= 2 else {
    fputs("usage: transcribe <audio-file> [result-file] [locale]\n", stderr)
    exit(2)
}
let resultURL = arguments.count >= 3 ? URL(fileURLWithPath: arguments[2]) : nil

func report(_ message: String) {
    if let resultURL {
        try? ("ERROR: " + message).write(to: resultURL, atomically: true, encoding: .utf8)
    } else {
        fputs(message + "\n", stderr)
    }
}

func pump(_ body: (@escaping () -> Void) -> Void) {
    let group = DispatchGroup()
    group.enter()
    body { group.leave() }
    let deadline = Date().addingTimeInterval(20)
    while group.wait(timeout: .now()) == .timedOut && Date() < deadline {
        RunLoop.current.run(mode: .default, before: Date().addingTimeInterval(0.2))
    }
}

let status = SFSpeechRecognizer.authorizationStatus()
let segmentsOnly = arguments.count >= 5 && arguments[4] == "--segments-authorized"
if segmentsOnly && status != .authorized {
    report("On-device speech review has not been authorized.")
    exit(3)
}
if status == .notDetermined {
    pump { done in
        SFSpeechRecognizer.requestAuthorization { _ in done() }
    }
}

if SFSpeechRecognizer.authorizationStatus() != .authorized {
    report("Speech recognition is off. Turn it on in System Settings → Privacy & Security → Speech Recognition.")
    exit(3)
}

let localeIdentifier = arguments.count >= 4 ? arguments[3] : "en-US"
let locale = Locale(identifier: localeIdentifier)
guard let recognizer = SFSpeechRecognizer(locale: locale), recognizer.isAvailable else {
    report("The \(locale.localizedString(forIdentifier: localeIdentifier) ?? localeIdentifier) speech recognizer is not available on this Mac.")
    exit(1)
}
guard recognizer.supportsOnDeviceRecognition else {
    report("On-device speech recognition for \(locale.localizedString(forIdentifier: localeIdentifier) ?? localeIdentifier) is not available on this Mac.")
    exit(1)
}

let url = URL(fileURLWithPath: arguments[1])
let request = SFSpeechURLRecognitionRequest(url: url)
request.shouldReportPartialResults = false
request.requiresOnDeviceRecognition = true

var transcript = ""
var segments: [[String: Any]] = []
var failure = ""
let group = DispatchGroup()
group.enter()
var finished = false

recognizer.recognitionTask(with: request) { result, error in
    if finished { return }
    if let result = result {
        transcript = result.bestTranscription.formattedString
        if segmentsOnly && result.isFinal {
            segments = result.bestTranscription.segments.map {
                ["text": $0.substring, "start": $0.timestamp, "duration": $0.duration]
            }
        }
        if result.isFinal {
            finished = true
            group.leave()
        }
        return
    }
    if let error {
        failure = error.localizedDescription
        finished = true
        group.leave()
    }
}

let deadline = Date().addingTimeInterval(30)
while group.wait(timeout: .now()) == .timedOut && Date() < deadline {
    RunLoop.current.run(mode: .default, before: Date().addingTimeInterval(0.2))
}

if transcript.isEmpty {
    report(failure.isEmpty ? "I couldn't make out any words." : failure)
    exit(1)
}

if let resultURL {
    if segmentsOnly {
        let data = try JSONSerialization.data(withJSONObject: ["text": transcript, "segments": segments])
        try data.write(to: resultURL, options: .atomic)
    } else {
        try transcript.write(to: resultURL, atomically: true, encoding: .utf8)
    }
} else {
    print(transcript)
}
