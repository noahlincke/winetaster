// Small macOS helper for winetaster. Built automatically on first use.
//
//   wt-helper windows [PID...]   on-screen windows (all, or owned by PIDs) as JSON
//   wt-helper stats IMAGE        average and max brightness (0-1) as JSON
//   wt-helper hud IMAGE          top-right HUD text and positions
//   wt-helper ocr IMAGE          recognized text lines as JSON (Apple Vision)
import AppKit
import CoreGraphics
import Foundation
import Vision

func emit(_ obj: Any) {
    let data = try! JSONSerialization.data(withJSONObject: obj)
    print(String(data: data, encoding: .utf8)!)
}

func loadImage(_ path: String) -> CGImage? {
    guard let src = CGImageSourceCreateWithURL(URL(fileURLWithPath: path) as CFURL, nil) else { return nil }
    return CGImageSourceCreateImageAtIndex(src, 0, nil)
}

func windows(_ pids: Set<Int32>) {
    let opts: CGWindowListOption = [.optionOnScreenOnly, .excludeDesktopElements]
    let list = CGWindowListCopyWindowInfo(opts, kCGNullWindowID) as? [[String: Any]] ?? []
    var out: [[String: Any]] = []
    for w in list {
        let pid = w[kCGWindowOwnerPID as String] as? Int32 ?? -1
        if !pids.isEmpty && !pids.contains(pid) { continue }
        let b = w[kCGWindowBounds as String] as? [String: Any] ?? [:]
        out.append([
            "id": w[kCGWindowNumber as String] ?? 0, "pid": pid,
            "owner": w[kCGWindowOwnerName as String] ?? "", "title": w[kCGWindowName as String] ?? "",
            "layer": w[kCGWindowLayer as String] ?? 0, "w": b["Width"] ?? 0, "h": b["Height"] ?? 0,
        ])
    }
    emit(out)
}

func stats(_ path: String) {
    guard let img = loadImage(path) else { emit(["error": "cannot read image"]); return }
    // Downsample to 64x64 grayscale and average.
    let size = 64
    var pixels = [UInt8](repeating: 0, count: size * size)
    let ctx = CGContext(data: &pixels, width: size, height: size, bitsPerComponent: 8, bytesPerRow: size,
                        space: CGColorSpaceCreateDeviceGray(), bitmapInfo: CGImageAlphaInfo.none.rawValue)!
    ctx.interpolationQuality = .medium
    ctx.draw(img, in: CGRect(x: 0, y: 0, width: size, height: size))
    let total = pixels.reduce(0) { $0 + Int($1) }
    let mean = Double(total) / Double(pixels.count) / 255.0
    let maxv = Double(pixels.max() ?? 0) / 255.0
    emit(["mean": mean, "max": maxv, "width": img.width, "height": img.height])
}

func ocr(_ path: String, hud: Bool = false) {
    guard let img = loadImage(path) else { emit(["error": "cannot read image"]); return }
    let req = VNRecognizeTextRequest()
    req.recognitionLevel = .accurate
    req.usesLanguageCorrection = false
    if hud {
        // Vision coordinates start in the lower left. Leave room for scaled displays.
        req.regionOfInterest = CGRect(x: 0.55, y: 0.45, width: 0.45, height: 0.55)
    }
    try? VNImageRequestHandler(cgImage: img, options: [:]).perform([req])
    let lines = req.results ?? []
    if hud {
        emit(lines.compactMap { item -> [String: Any]? in
            guard let text = item.topCandidates(1).first?.string else { return nil }
            let box = item.boundingBox
            return ["text": text, "x": box.minX, "y": box.midY, "h": box.height]
        })
    } else {
        emit(lines.compactMap { $0.topCandidates(1).first?.string })
    }
}

let args = Array(CommandLine.arguments.dropFirst())
switch args.first {
case "windows": windows(Set(args.dropFirst().compactMap { Int32($0) }))
case "stats" where args.count == 2: stats(args[1])
case "hud" where args.count == 2: ocr(args[1], hud: true)
case "ocr" where args.count == 2: ocr(args[1])
default:
    FileHandle.standardError.write("usage: wt-helper windows [PID...] | stats IMAGE | ocr IMAGE | hud IMAGE\n".data(using: .utf8)!)
    exit(2)
}
