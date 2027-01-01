import AppKit

// Pure fixture tests. No browser, Apple Events, live playback or network.
@main
enum VideoHandoffTests {
  static func main() throws {
    let id = "A0-b_CdEF91"
    let watch = "https://www.youtube.com/watch?v=" + id
    for url in [watch, watch + "&t=24s&list=discard", "https://youtu.be/" + id + "?si=ignored",
                "https://m.youtube.com/shorts/" + id, "https://youtube.com/live/" + id,
                "https://www.youtube.com/embed/" + id] {
      precondition(VideoHandoff.videoID(url) == id)
    }
    for url in ["http://www.youtube.com/watch?v=" + id, watch + "&v=" + id, watch + "!",
                "https://youtube.com.example.test/watch?v=" + id, "https://user@youtu.be/" + id,
                "https://youtu.be:443/" + id, "https://youtube.com/redirect?q=" + watch,
                "https://youtu.be/watch?v=" + id, "https://youtu.be/" + id + "/another",
                watch + "%0a", watch + "\n", id, "https://youtu.be/not-an-id"] {
      precondition(VideoHandoff.videoID(url) == nil, "Unsafe input accepted")
    }
    precondition(VideoHandoff.titleMatches("Example - YouTube", "Example"))
    precondition(VideoHandoff.titleMatches("(12) Example   Video - YouTube", "Example Video"))
    precondition(!VideoHandoff.titleMatches("Example Video - YouTube", "Example"))
    precondition(!VideoHandoff.titleMatches("Example - YouTube", ""))
    let now: [String: Any] = [
      "processIdentifier": 101, "bundleIdentifier": "com.google.Chrome",
      "title": "Example", "artist": "Test", "contentItemIdentifier": "opaque",
      "playing": true, "elapsedTimeNowMicros": 5_100_000, "durationMicros": 1_800_000_000
    ]
    func frame(_ changes: [String: Any] = [:]) -> Data {
      try! JSONSerialization.data(withJSONObject: now.merging(changes) { _, new in new })
    }
    let direct = VideoHandoff.resolve(now: { frame(["contentItemIdentifier": watch]) },
      chrome: { _, _, _ in fatalError("Metadata did not require a browser query") })
    precondition(direct == VideoHandoff(id: id, position: 5.1, playing: true))
    let object = try JSONSerialization.jsonObject(with: JSONEncoder().encode(direct)) as! [String: Any]
    precondition(Set(object.keys) == ["id", "position", "playing"])
    func lookup(_ next: [String: Any], url: String? = nil) -> VideoHandoff? {
      var frames = [frame(), frame(next)]
      return VideoHandoff.resolve(now: { frames.removeFirst() }) { pid, bundle, title in
        precondition(pid == 101 && bundle == "com.google.Chrome" && title == "Example")
        return url ?? watch
      }
    }
    let paused = lookup(["playing": false, "elapsedTimeNowMicros": 601_250_000])
    precondition(paused == VideoHandoff(id: id, position: 601.25, playing: false))
    precondition(lookup(["elapsedTimeNowMicros": 2_000_000_000])?.position == 1800)
    precondition(lookup(["elapsedTimeNowMicros": -1]) == nil)
    precondition(lookup(["title": "Other"]) == nil)
    precondition(lookup(["processIdentifier": 102]) == nil)
    precondition(lookup(["contentItemIdentifier": "changed"]) == nil)
    precondition(lookup([:], url: "https://other.test/watch?v=" + id) == nil)
    precondition(VideoHandoff.resolve(now: { frame() }, chrome: { _, _, _ in nil }) == nil)
    precondition(VideoHandoff.resolve(now: { frame(["bundleIdentifier": "com.spotify.client"]) },
      chrome: { _, _, _ in fatalError("Wrong app") }) == nil)
    // Exercise the native Apple event descriptors with a fake event sink.
    // Incognito windows must receive only the mode query. No URL lookups
    // are permitted before a unique title match.
    typealias D = NSAppleEventDescriptor
    func browser(_ titles: [String], after: String = "Example") -> (String?, Int) {
      let windows = D.list()
      let normal = D.record().coerce(toDescriptorType: DescType(typeObjectSpecifier))!
      let privateSpec = D.record()
      privateSpec.setDescriptor(D(int32: 2), forKeyword: AEKeyword(keyAEKeyData))
      let incognito = privateSpec.coerce(toDescriptorType: DescType(typeObjectSpecifier))!
      windows.insert(incognito, at: 1)
      windows.insert(normal, at: 2)
      var urls = 0, names = 0
      func code(_ s: String) -> OSType { s.utf8.reduce(0) { $0 << 8 | OSType($1) } }
      let result = VideoHandoff.Chrome.find("Example") { object in
        let kind = object.forKeyword(AEKeyword(keyAEDesiredClass))!.typeCodeValue
        if kind == code("cwin") { return windows }
        if kind == code("CrTb") { return normal }
        precondition(kind == code("prop"))
        let container = object.forKeyword(AEKeyword(keyAEContainer))!
        let key = object.forKeyword(AEKeyword(keyAEKeyData))!.typeCodeValue
        if key == code("mode") { return D(string: container.data == incognito.data ? "incognito" : "normal") }
        precondition(container.data != incognito.data)
        if key == code("URL ") { urls += 1; return D(string: watch) }
        if key == code("ldng") { return D(boolean: false) }
        precondition(key == code("pnam"))
        if container.forKeyword(AEKeyword(keyAEDesiredClass))?.typeCodeValue == code("CrTb") {
          precondition(container.forKeyword(AEKeyword(keyAEContainer))?.data == normal.data)
          let list = D.list()
          for (i, title) in titles.enumerated() { list.insert(D(string: title), at: i + 1) }
          return list
        }
        names += 1
        return D(string: names == 1 ? "Example" : after)
      }
      return (result, urls)
    }
    precondition(browser(["Unrelated", "Example - YouTube"]) == (watch, 1))
    precondition(browser(["Unrelated"]) == (nil, 0))
    precondition(browser(["Example", "Example - YouTube"]) == (nil, 0))
    precondition(browser(["Example"], after: "Navigated") == (nil, 1))
    print("Video URL, player identity and minimal handoff tests passed")
  }
}
