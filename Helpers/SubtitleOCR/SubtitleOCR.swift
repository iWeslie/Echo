// Offline frame OCR worker. One bounded batch per process; no network or model downloads.
import Foundation
import Vision
import ImageIO

struct Input: Decodable { let images: [String]; let roi: [Double] }
struct Frame: Encodable { let text: String; let confidence: Float }
do {
  let input = try JSONDecoder().decode(Input.self, from: CommandLine.arguments.count > 1 ? Data(contentsOf: URL(fileURLWithPath: CommandLine.arguments[1])) : FileHandle.standardInput.readDataToEndOfFile())
  guard input.roi.count == 4, input.roi.allSatisfy({ $0.isFinite && $0 >= 0 && $0 <= 1 }),
    input.roi[2] > 0, input.roi[3] > 0, input.roi[0] + input.roi[2] <= 1.000001,
    input.roi[1] + input.roi[3] <= 1.000001, input.images.count <= 64 else {
    throw NSError(domain: "OCR", code: 1, userInfo: [NSLocalizedDescriptionKey: "无效的画面识别区域"])
  }
  let results: [Frame] = try input.images.map { path in
    try autoreleasepool {
      let request = VNRecognizeTextRequest()
      request.recognitionLevel = .accurate
      request.recognitionLanguages = ["zh-Hans", "zh-Hant", "en-US"]
      request.usesLanguageCorrection = true
      request.minimumTextHeight = 0.012
      // UI stores top-left normalized video coordinates. Vision uses a bottom-left origin.
      request.regionOfInterest = CGRect(x: input.roi[0], y: 1-input.roi[1]-input.roi[3],
                                       width: input.roi[2], height: input.roi[3])
      try VNImageRequestHandler(url: URL(fileURLWithPath: path)).perform([request])
      let lines = (request.results ?? []).sorted { a, b in
        abs(a.boundingBox.midY-b.boundingBox.midY) > 0.025
          ? a.boundingBox.midY > b.boundingBox.midY : a.boundingBox.minX < b.boundingBox.minX
      }.compactMap { $0.topCandidates(1).first }.filter { $0.confidence >= 0.25 }
      return Frame(text: lines.map(\.string).joined(separator: " "),
                   confidence: lines.map(\.confidence).min() ?? 0)
    }
  }
  FileHandle.standardOutput.write(try JSONEncoder().encode(results))
} catch {
  FileHandle.standardError.write(Data(error.localizedDescription.utf8)); exit(1)
}
