import AVFoundation
import AppKit

@main struct VideoPreviewProbe {
  @MainActor static func main() async throws {
    let source=URL(fileURLWithPath:CommandLine.arguments[1])
    let destination=URL(fileURLWithPath:CommandLine.arguments[2])
    let asset=AVURLAsset(url:source)
    guard try await asset.load(.isPlayable) else { throw NSError(domain:"Preview",code:1) }
    let duration=try await asset.load(.duration).seconds
    let generator=AVAssetImageGenerator(asset:asset)
    generator.appliesPreferredTrackTransform=true
    generator.requestedTimeToleranceBefore = .zero
    generator.requestedTimeToleranceAfter = .zero
    var frames:[[String:Any]]=[]
    for seconds in [0.0,60.0,1200.0,max(0,duration-1)] {
      let began=ContinuousClock.now
      let frame=try await generator.image(at:CMTime(seconds:seconds,preferredTimescale:60000))
      let elapsed=began.duration(to:.now)
      frames.append(["requested_s":seconds,"actual_s":frame.actualTime.seconds,
        "width":frame.image.width,"height":frame.image.height,
        "elapsed_ms":Double(elapsed.components.seconds)*1000+Double(elapsed.components.attoseconds)/1e15])
    }
    let player=AVPlayer(url:source)
    player.isMuted=true;player.automaticallyWaitsToMinimizeStalling=false
    let seeked=await player.seek(to:CMTime(seconds:90,preferredTimescale:600),toleranceBefore:.zero,toleranceAfter:.zero)
    guard seeked else { throw NSError(domain:"Preview",code:2) }
    player.play()
    try await Task.sleep(for:.seconds(2))
    let current=player.currentTime().seconds
    player.pause();player.replaceCurrentItem(with:nil)
    guard current>91 else { throw NSError(domain:"Preview",code:3,userInfo:[NSLocalizedDescriptionKey:"Playback did not advance: \(current)"]) }
    let report:[String:Any]=["playable":true,"duration_s":duration,"frames":frames,"playback_after_2s":current,"seeked":seeked]
    let data=try JSONSerialization.data(withJSONObject:report,options:[.prettyPrinted,.sortedKeys])
    try data.write(to:destination)
    print(String(decoding:data,as:UTF8.self))
  }
}
