import AVFoundation
import XCTest
@testable import VoiceDock

final class VideoStudioTests: XCTestCase {
  func testSubtitleRegionUsesActualLetterboxedVideoRatherThanEntireView() {
    let landscape=SubtitleRegion.videoRect(in:CGSize(width:800,height:800),aspect:16.0/9)
    XCTAssertEqual(landscape.width,800)
    XCTAssertEqual(landscape.height,450)
    XCTAssertEqual(landscape.minY,175)
    let portrait=SubtitleRegion.videoRect(in:CGSize(width:800,height:450),aspect:9.0/16)
    XCTAssertEqual(portrait.height,450)
    XCTAssertEqual(portrait.width,253.125)
    XCTAssertEqual(portrait.minX,273.4375)
  }
  func testSubtitleSelectionNeverMovesOrResizesBeyondVideoPixels() {
    let region=SubtitleRegion([0.1,0.7,0.8,0.2])
    let moved=region.moved(dx:10,dy:10)
    XCTAssertEqual(moved.x,0.2,accuracy:0.00001)
    XCTAssertEqual(moved.y,0.8,accuracy:0.00001)
    let resized=region.resized(dx:10,dy:10)
    XCTAssertEqual(resized.width,0.9,accuracy:0.00001)
    XCTAssertEqual(resized.height,0.3,accuracy:0.00001)
    XCTAssertEqual(region.resized(dx:-10,dy:-10).width,0.03)
    XCTAssertEqual(region.moved(dx:-10,dy:-10).y,0)
  }
  @MainActor func testActualVideoFixtureCanSeekAcrossSelectedRange() async throws {
    let url=URL(fileURLWithPath:#filePath).deletingLastPathComponent().deletingLastPathComponent()
      .deletingLastPathComponent().deletingLastPathComponent()
      .appendingPathComponent("outputs/qa/video-studio-fixtures/episode-01.mp4")
    guard FileManager.default.fileExists(atPath:url.path) else { throw XCTSkip("Run video studio acceptance to create its labelled fixture") }
    let asset=AVURLAsset(url:url)
    let tracks=try await asset.loadTracks(withMediaType:.video)
    XCTAssertEqual(tracks.count,1)
    let player=AVPlayer(url:url)
    let success=await player.seek(to:CMTime(seconds:3,preferredTimescale:16000),toleranceBefore:.zero,toleranceAfter:.zero)
    XCTAssertTrue(success)
    XCTAssertEqual(player.currentTime().seconds,3,accuracy:0.05)
    player.pause()
  }
}
