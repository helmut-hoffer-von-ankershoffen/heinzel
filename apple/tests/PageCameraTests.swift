import Foundation
import WebKit

/// Who may ask for the camera, and how a page learns that the app has one. No camera is opened and nobody is asked.
@main private struct PageCameraTests {
    static func main() {
        let here = Endpoint("https://studio.example.test")!
        let own = URL(string: "https://studio.example.test/chats/pip?view=1")
        for type in [WKMediaCaptureType.camera, .microphone] {
            precondition(here.permitsCapture(type, by: own, inMainFrame: true), "the workspace's own page may ask")
            precondition(!here.permitsCapture(type, by: own, inMainFrame: false), "a frame may not, whoever's it is")
            for other in ["https://www.youtube.com/embed/abcdefghijk", "https://studio.example.test:8443/",
                          "http://studio.example.test/", "https://pat@studio.example.test/", "about:blank"] {
                precondition(!here.permitsCapture(type, by: URL(string: other), inMainFrame: true), "\(other) may not ask")
                precondition(!here.permitsCapture(type, by: URL(string: other), inMainFrame: false), "\(other) in a frame")
            }
            precondition(!here.permitsCapture(type, by: nil, inMainFrame: true), "nor a page without an address")
        }
        precondition(!here.permitsCapture(.cameraAndMicrophone, by: own, inMainFrame: true), "never both at once")

        precondition(Endpoint.cameraMember(["NSCameraUsageDescription": "Take a photo."]) == "camera: true,")
        for info in [nil, [:], ["NSCameraUsageDescription": ""]] as [[String: Any]?] {
            precondition(Endpoint.cameraMember(info).isEmpty, "an app that declares no camera says nothing of one")
        }
        print("PASS: only the workspace's own page may ask for the camera")
    }
}
