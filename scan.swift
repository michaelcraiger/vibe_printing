// Builds a 3D model from a folder of photos with macOS's own Object Capture.
// Everything stays on this Mac. Run by vibe_printing.py: scan <photo folder> <output folder>

import Foundation
import RealityKit

func say(_ text: String) {
    print(text)
    fflush(stdout)
}

func fail(_ text: String) -> Never {
    FileHandle.standardError.write(Data((text + "\n").utf8))
    exit(1)
}

guard CommandLine.arguments.count == 3 else { fail("Usage: scan <photo folder> <output folder>") }
guard PhotogrammetrySession.isSupported else { fail("This Mac can't run Object Capture.") }

let photos = URL(fileURLWithPath: CommandLine.arguments[1], isDirectory: true)
let output = URL(fileURLWithPath: CommandLine.arguments[2], isDirectory: true)

var configuration = PhotogrammetrySession.Configuration()
configuration.featureSensitivity = .high  // Skin has few sharp details to match between photos.
configuration.isObjectMaskingEnabled = true  // Leave the room behind.

func report(_ session: PhotogrammetrySession) async throws {
    var unused = 0
    var lastPercent = -5
    for try await message in session.outputs {
        switch message {
        case .requestProgress(_, let fraction):
            let percent = Int(fraction * 100)
            if percent >= lastPercent + 5 {
                lastPercent = percent
                say("  \(percent)%")
            }
        case .invalidSample(_, let reason):
            unused += 1
            say("  Can't use one photo: \(reason)")
        case .skippedSample:
            unused += 1
        case .stitchingIncomplete:
            say("  Warning: some photos didn't join up, so parts may be missing.")
        case .requestError(_, let error):
            fail("The scan failed: \(error.localizedDescription)")
        case .processingCancelled:
            fail("The scan was cancelled.")
        case .processingComplete:
            if unused > 0 { say("  \(unused) photos weren't used.") }
            exit(0)
        default:
            break
        }
    }
    fail("The scan stopped early.")
}

do {
    let session = try PhotogrammetrySession(input: photos, configuration: configuration)
    Task {
        do {
            try await report(session)
        } catch {
            fail("The scan failed: \(error.localizedDescription)")
        }
    }
    // Giving a folder instead of a .usdz file makes it write an OBJ.
    try session.process(requests: [.modelFile(url: output, detail: .full)])
    RunLoop.main.run()
} catch {
    fail("The scan failed: \(error.localizedDescription)")
}
