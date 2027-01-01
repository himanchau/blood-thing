#!/bin/sh
# Read-only DMG and synthetic pairing checks. Never launch the real device helper.
set -eu
cd "$(dirname "$0")/.."
umask 077
tmp=$(mktemp -d)
physical=$(cd "$tmp" && pwd -P)
cleanup() {
    for attempt in 1 2 3 4; do
        if ! mount | grep -Fq " on $physical/mount "; then
            rm -rf "$tmp"
            return
        fi
        hdiutil detach -quiet "$tmp/mount" || sleep 1
    done
    echo "Could not confirm detach of $tmp/mount" >&2
    exit 1
}
trap cleanup EXIT
mkdir "$tmp/mount"
hdiutil attach -readonly -nobrowse -quiet -mountpoint "$tmp/mount" dist/Dash-arm64.dmg
app="$tmp/mount/Dash.app"
bin="$app/Contents/MacOS"
res="$app/Contents/Resources"
codesign --verify --strict --deep "$app"
for file in "$bin"/*; do
    test "$(lipo -archs "$file")" = arm64
    vtool -show-build "$file" | grep -q 'minos 15.0'
    if otool -L "$file" | tail -n +2 | grep -Eq '(/Users/|/opt/homebrew/|/usr/local/|[Pp]ython)'; then exit 1; fi
    if strings "$file" | grep -Fq "$HOME/"; then echo "Unexpected home path in $(basename "$file")"; exit 1; fi
done
test ! -n "$(find "$app" -name '*.py' -o -name '*.pyc' -o -name 'radio.json' -o -name '*.dashlink')"
(cd "$res/device" && shasum -a 256 -c SHA256SUMS && shasum -a 256 -c package.sha256)
cat > "$tmp/main.swift" <<'SWIFT'
import Foundation
import LocalAuthentication
import Security
import CryptoKit
let path = CommandLine.arguments[1]
let home = URL(fileURLWithPath:CommandLine.arguments[2])
let rt = try Runtime(bundle:Bundle(path:path)!,directory:home)
let env = rt.task("dash-host").environment!
let control = env["DASH_MEDIA_CONTROL"]!
let encoder = env["DASH_FFMPEG"]!
let library = env["DASH_SPOTIFY_LIBRARY"]!
for tool in [control, encoder, library] {
    precondition(tool.hasPrefix(path + "/Contents/") && FileManager.default.isExecutableFile(atPath: tool))
}
let id = String(repeating: "Z",count:22)
let link = "https://open.spotify.com/playlist/" + id + "?si=discard"
let pin = SpotifyLibrary.Entry(link,"Drive")!
precondition(pin.uri == "spotify:playlist:" + id)
precondition(SpotifyLibrary.Entry(link.replacingOccurrences(of:"open.spotify.com",with:"untrusted.test"),"No") == nil)
let track = SpotifyLibrary.Entry("spotify:track:" + id, "Recent")!
let list = try SpotifyLibrary.update(home) { list in
    try list.pin(pin)
    list.heard(track)
    list.heard(track)
}
precondition(list.recent.count == 1 && list.rows.count == 2)
let pinned = try SpotifyLibrary.update(home) { try $0.toggle("pick:" + track.uri) }
precondition(pinned.rows.count == 2 && pinned.rows.first?["label"] == "Favorites")
let unpinned = try SpotifyLibrary.update(home) { try $0.toggle("pick:" + track.uri) }
precondition(unpinned.rows.last?["label"] == "Recently played")

// Verify scope, state, callback isolation, PKCE and account pages without a real account.
let silent = SpotifyKey.options(manual: false)
precondition((silent[kSecUseAuthenticationContext as String] as? LAContext)?.interactionNotAllowed == true)
precondition((SpotifyKey.options(manual: true)[kSecUseAuthenticationContext as String] as? LAContext)?.interactionNotAllowed == false)
precondition(silent[kSecAttrService as String] as? String == "org.blood-thing.Dash.spotify")
precondition(silent[kSecAttrAccount as String] as? String == "refresh")
precondition(SpotifyKey.build != nil)
let login = SpotifyLogin(String(repeating: "f", count: 32))!
precondition(SpotifyLogin("not-an-id") == nil)
let query = URLComponents(url: login.url, resolvingAgainstBaseURL: false)!.queryItems!
let challenge = Data(SHA256.hash(data: Data(login.verifier.utf8))).base64EncodedString()
  .replacingOccurrences(of: "+", with: "-").replacingOccurrences(of: "/", with: "_")
  .replacingOccurrences(of: "=", with: "")
precondition(query.contains(URLQueryItem(name: "code_challenge", value: challenge)))
precondition(!login.url.absoluteString.contains(login.verifier))
precondition(!SpotifyLogin.scopes.contains("modify"))
let callback = SpotifyLogin.redirect + "?state=" + login.state + "&code=test"
precondition(login.code(URL(string: callback)!) == "test")
for root in ["", "/"] {
    for fragment in ["", "#"] {
        let value = SpotifyLogin.redirect + root + "?code=example&state=" + login.state + fragment
        precondition(login.code(URL(string: value)!) == "example")
    }
}
for suffix in ["/other", ":8080", "@example.org", "/%2f", "/."] {
    let value = SpotifyLogin.redirect + suffix + "?code=wrong&state=" + login.state
    precondition(login.code(URL(string: value)!) == nil)
}
precondition(SpotifyLogin(login.client)!.code(URL(string: callback)!) == nil)
precondition(login.code(URL(string: callback + "#fragment")!) == nil)
precondition(login.code(URL(string: callback.replacingOccurrences(of: "://callback", with: "://callback.example"))!) == nil)
for invalid in [callback + "&state=x", callback + "&code=x", callback + "&error=denied",
                callback.replacingOccurrences(of: login.state, with: "wrong"),
                callback.replacingOccurrences(of: "callback", with: "different")] {
    precondition(login.code(URL(string: invalid)!) == nil)
}
let cover = "https://i.scdn.co/image/" + String(repeating:"a",count:40)
let small = "https://i.scdn.co/image/" + String(repeating:"b",count:40)
let mosaic = "https://mosaic.scdn.co/640/" + String(repeating: "c", count: 160)
precondition(SpotifyLibrary.Entry.isCover(mosaic))
precondition(!SpotifyLibrary.Entry.isCover(mosaic + "a"))
precondition(SpotifyLibrary.Entry(link, String(repeating:"界",count:100))?.title.utf8.count == 240)
let album: [String:Any] = ["images": [["width": 64,"url": small],["width":300,"url":cover],["width":240,"url":"https://example.org/image"]]]
let song: [String:Any] = ["track": ["uri": track.uri, "name": "Sample", "artists": [["name":"Artist"]], "album":album]]
let dataTracks = try JSONSerialization.data(withJSONObject: ["items": [song, song, NSNull()], "next": "unused"])
let tracks = try SpotifyAPI.parse(dataTracks, playlists: false)
precondition(tracks.more && tracks.items.count == 1 && tracks.items.first?.subtitle == "Artist")
let collection = try JSONSerialization.data(withJSONObject: ["items": [["uri":pin.uri,"name":"Drive","images":[["url":cover]]]]])
let playlists = try SpotifyAPI.parse(collection, playlists: true)
precondition(!playlists.more && playlists.items.first?.uri == pin.uri && playlists.items.first?.artwork == cover)
precondition(!SpotifyLibrary.Entry.isCover(cover + "?token=no"))
let snapshot = SpotifySnapshot(recent: [], liked: tracks.items, playlists: playlists.items)
try JSONEncoder().encode(snapshot).write(to: SpotifySnapshot.file(home), options: .atomic)
let restored = SpotifySnapshot.load(home)!
precondition(restored.menu.map { $0["id"]! } == ["section:recent","section:liked","section:playlists"])
let section = try restored.rows("section:liked")
precondition(section.first?["id"] == "pick:" + track.uri)
precondition(section.first?["artwork"] == cover)

guard rt.adb == rt.tool else { fatalError("No fixture") }
let candidates = try rt.discover()
precondition(candidates == "TEST-001")
try rt.verify(candidates)
do { try rt.verify("OTHER"); fatalError("verified wrong unit") } catch {}
let data = try JSONSerialization.data(withJSONObject:["unit":SHA256.hash(data:Data(candidates.utf8)).map{String(format:"%02x",$0)}.joined(),"address":"01:02:03:AB:CD:EF","key":String(repeating:"a",count:64)])
let source = home.appendingPathComponent("fixture")
try data.write(to:source)
try rt.importPairing(source,for:candidates)
do { try rt.importPairing(source,for:"OTHER"); fatalError("imported wrong key") } catch {}
try rt.pairBluetooth(candidates)
let attrs = try FileManager.default.attributesOfItem(atPath:rt.radio.path)
precondition((attrs[.posixPermissions] as? Int) == 0o600)
let paired = try JSONSerialization.jsonObject(with:Data(contentsOf:rt.radio)) as! [String:String]
precondition(paired["key"]!.count == 64 && paired["key"]! != String(repeating:"a",count:64))
SWIFT
mkdir -p "$tmp/home/platform-tools"
cat > "$tmp/home/platform-tools/adb" <<'ADB'
#!/bin/sh
set -eu
if [ "$1" = devices ]; then printf 'List of devices attached\nTEST-001 device usb:1-4 model:Car_Thing\n'; exit; fi
test "$1" = -s && test "$2" = TEST-001 || exit 1
case "$3" in
    push) test "$(wc -c < "$4")" -eq 32 && test "$5" = /var/blood-thing/pair-abc123/key;;
    shell) case "$4" in
      *'sha256sum -cs SHA256SUMS'*) printf 'STATUS 1 1 0 %064d -\r\nREADY\r\n' 1;;
      *org.bluez.Adapter1*) echo "(<'01:02:03:AB:CD:EF'>,)";;
      *'mktemp -d '*) echo /var/blood-thing/pair-abc123;;
      *'supervisorctl stop blood-thing'*'mv -Tf '*bridge.key*) echo PAIRED;;
      *'rmdir '*) : ;;
      *) exit 2;;
    esac;;
    *) exit 3;;
esac
ADB
chmod 700 "$tmp/home/platform-tools/adb"
swiftc apps/spotify/Library.swift apps/spotify/SpotifyAPI.swift apps/spotify/SpotifyLogin.swift macos/Runtime.swift macos/Pairing.swift "$tmp/main.swift" -o "$tmp/check"
"$tmp/check" "$app" "$tmp/home"
(cd "$res" && env -i PATH=/nonexistent HOME="$tmp/home" "$bin/dash-host" catalog > /dev/null)
env -i PATH=/usr/bin:/bin "$res/media/bin/media-control" version | grep 'media-control 0.9.1'
env -i PATH=/usr/bin:/bin "$bin/dash-ffmpeg" -hide_banner -encoders | grep 'libvpx '
env -i PATH=/usr/bin:/bin DASH_HOME="$tmp/home" "$bin/dash-library" list "" "" "" "" "" | grep -q "Recently Played"
env -i PATH=/usr/bin:/bin DASH_HOME="$tmp/home" "$bin/dash-library" section:liked "" "" "" "" "" | grep -q 'Sample'
rm "$tmp/home/spotify-account.json"
env -i PATH=/usr/bin:/bin DASH_HOME="$tmp/home" "$bin/dash-library" list "" "" "" "" "" | grep -q 'Favorites'
"$bin/dash-pip" check | grep -q OK
swiftc -swift-version 5 -warnings-as-errors apps/video/VideoHandoff.swift tests/VideoHandoffTests.swift -o "$tmp/check-handoff"
"$tmp/check-handoff"
test -x "$bin/dash-handoff"
swiftc -swift-version 5 -warnings-as-errors apps/video/YouTubeControl.swift tests/YouTubeControlTests.swift -o "$tmp/check-control"
"$tmp/check-control"
"$bin/dash-ffmpeg" -hide_banner -demuxers | grep 'rawvideo'
test -s "$tmp/mount/Video Sources/ffmpeg-8.1.4.tar.xz"
echo 'Packaged app, signed helpers and synthetic pairing passed'
