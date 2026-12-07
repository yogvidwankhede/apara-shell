// ocr: read text + positions from an image with Apple's Vision framework.
// usage: ocr image.png   -> JSON [{"text":..,"x":..,"y":..,"w":..,"h":..,"conf":..}] in image pixels, origin top-left
import Foundation
import Vision
import AppKit

guard CommandLine.arguments.count > 1,
      let img = NSImage(contentsOfFile: CommandLine.arguments[1]),
      let cg = img.cgImage(forProposedRect: nil, context: nil, hints: nil) else {
    FileHandle.standardError.write("cannot read image\n".data(using: .utf8)!); exit(2)
}
let W = Double(cg.width), H = Double(cg.height)
var out: [[String: Any]] = []
let req = VNRecognizeTextRequest { r, _ in
    for o in (r.results as? [VNRecognizedTextObservation]) ?? [] {
        guard let c = o.topCandidates(1).first else { continue }
        let b = o.boundingBox
        out.append(["text": c.string, "x": Int(b.minX * W), "y": Int((1 - b.maxY) * H),
                    "w": Int(b.width * W), "h": Int(b.height * H), "conf": Double(c.confidence)])
    }
}
req.recognitionLevel = .accurate
req.usesLanguageCorrection = true
try VNImageRequestHandler(cgImage: cg, options: [:]).perform([req])
let data = try JSONSerialization.data(withJSONObject: ["width": Int(W), "height": Int(H), "items": out])
print(String(data: data, encoding: .utf8)!)
