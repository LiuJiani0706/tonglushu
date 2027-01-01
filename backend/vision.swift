import Foundation
import Vision
do {
    let image = FileHandle.standardInput.readDataToEndOfFile()
    let request = VNRecognizeTextRequest()
    request.recognitionLanguages = ["zh-Hans", "en-US"]
    request.recognitionLevel = .accurate
    request.usesLanguageCorrection = false
    try VNImageRequestHandler(data: image).perform([request])
    let lines = (request.results ?? []).compactMap { observation -> [String:Any]? in
        guard let line = observation.topCandidates(1).first else {return nil}
        let box=observation.boundingBox
        return ["text":line.string, "confidence":line.confidence,
                "x":box.minX,"y":1-box.maxY,"w":box.width,"h":box.height]
    }
    FileHandle.standardOutput.write(try JSONSerialization.data(withJSONObject:lines))
} catch {
    exit(1)
}
