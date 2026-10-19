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
  func testMultipleRangesReplaceOverlapWithoutDuplicatingSourceAudio() {
    let initial=StudioTimelineState().adding(start:1,end:8).adding(start:12,end:17)
    XCTAssertEqual(initial.selected.count,2)
    let next=initial.adding(start:4,end:14)
    XCTAssertEqual(next.ranges.map(\.start),[1,4,14])
    XCTAssertEqual(next.ranges.map(\.end),[4,14,17])
    XCTAssertEqual(next.ranges.reduce(0) { $0+$1.duration },16,accuracy:0.001)
  }
  func testBladeSplitsSourceAndPreservesReferenceSelection() {
    var source=StudioTimelineState().cutting(at:5,duration:20)
    XCTAssertEqual(source.ranges.map(\.duration),[5,15])
    XCTAssertTrue(source.selected.isEmpty)
    source.ranges[1].selected=true
    let cut=source.cutting(at:10,duration:20)
    XCTAssertEqual(cut.ranges.map(\.duration),[5,5,10])
    XCTAssertEqual(cut.selected.count,2)
    XCTAssertEqual(cut.cutting(at:10.01,duration:20),cut)
  }
  func testTimelineEditsRoundTripWithoutLosingSelections() throws {
    let state=StudioTimelineState().adding(start:1.25,end:6.75).adding(start:10,end:14)
    XCTAssertEqual(try JSONDecoder().decode(StudioTimelineState.self,from:JSONEncoder().encode(state)),state)
  }

  @MainActor func testPassiveVideoLayerCanContinuouslyResizeWithoutWindowConstraintChanges() {
    let view=StudioVideoSurfaceView()
    view.videoLayer.player=AVPlayer()
    XCTAssertEqual(view.intrinsicContentSize.width,NSView.noIntrinsicMetric)
    for index in 0..<250 {
      view.frame=NSRect(x:0,y:0,width:720+index%5,height:210+index%180)
      view.needsLayout=true;view.layoutSubtreeIfNeeded()
      XCTAssertEqual(view.videoLayer.frame,view.bounds)
      XCTAssertTrue(view.constraints.isEmpty)
    }
    view.videoLayer.player=nil
  }

  @MainActor func testActualVideoEmitsCompletionAtReviewClipBoundary() async throws {
    let url=URL(fileURLWithPath:#filePath).deletingLastPathComponent().deletingLastPathComponent()
      .deletingLastPathComponent().deletingLastPathComponent()
      .appendingPathComponent("outputs/qa/video-studio-fixtures/episode-01.mp4")
    guard FileManager.default.fileExists(atPath:url.path) else { throw XCTSkip("Video acceptance fixture required") }
    let item=AVPlayerItem(url:url)
    item.forwardPlaybackEndTime=CMTime(seconds:0.5,preferredTimescale:16000)
    let player=AVPlayer(playerItem:item);player.isMuted=true;player.automaticallyWaitsToMinimizeStalling=false
    let ended=expectation(forNotification:.AVPlayerItemDidPlayToEndTime,object:item)
    player.play()
    await fulfillment(of:[ended],timeout:8)
    XCTAssertEqual(player.currentTime().seconds,0.5,accuracy:0.04)
    player.pause();player.replaceCurrentItem(with:nil)
  }

  func testSwitchingMediaChoosesReviewCandidateRatherThanHigherScoringReference() throws {
    func clip(_ id:String,_ start:Int,_ score:Double) throws -> Clip {
      let row:[String:Any]=["id":id,"media_id":"media_a","start_ms":start,"end_ms":start+4000,
        "text":"speech","dur_s":4,"score":score,"status":"pending","speaker_cluster":"speaker",
        "seed":id.hasPrefix("reference_") ? 1 : 0,"lufs":-20,"clip_ratio":0]
      return try JSONDecoder().decode(Clip.self,from:JSONSerialization.data(withJSONObject:row))
    }
    let reference=try clip("reference_high",200,1)
    let later=try clip("candidate_later",8000,0.99)
    let first=try clip("candidate_first",0,0.8)
    XCTAssertEqual(Clip.firstCandidate(in:[reference,later,first],mediaID:"media_a")?.id,first.id)
    XCTAssertNil(Clip.firstCandidate(in:[reference],mediaID:"media_a"))
  }

}
