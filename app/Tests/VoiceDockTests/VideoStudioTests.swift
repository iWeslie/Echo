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
    XCTAssertEqual(cut.cutting(at:10.0001,duration:20),cut)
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

  func testPinchPreservesTimeUnderPointerAndCanReturnToOriginalZoom() {
    let initial=StudioTimelineViewport(duration:120,start:20,zoom:4)
    let next=initial.magnifying(delta:0.3,anchor:0.7)
    XCTAssertGreaterThan(next.zoom,initial.zoom)
    XCTAssertEqual(next.start+next.span*0.7,initial.start+initial.span*0.7,accuracy:0.000001)
    let back=next.magnifying(delta:-0.3,anchor:0.7)
    XCTAssertEqual(back.start,initial.start,accuracy:0.000001)
    XCTAssertEqual(back.zoom,initial.zoom,accuracy:0.000001)
  }
  func testHorizontalScrollTracksVisibleScaleAndClampsAtSourceBounds() {
    let initial=StudioTimelineViewport(duration:120,start:20,zoom:4)
    XCTAssertEqual(initial.scrolling(delta:-100,width:1000).start,23,accuracy:0.000001)
    XCTAssertEqual(initial.scrolling(delta:10000,width:1000).start,0)
    XCTAssertEqual(initial.scrolling(delta:-10000,width:1000).start,90)
    let full=StudioTimelineViewport(duration:120,start:0,zoom:1)
    XCTAssertEqual(full.scrolling(delta:-200,width:1000).start,0)
  }
  func testLongVideoZoomReachesFineTrimScaleWithoutInvalidViewport() {
    let initial=StudioTimelineViewport(duration:2257,start:0,zoom:1)
    let fine=initial.settingZoom(1e9,anchor:0.5)
    XCTAssertEqual(fine.span,0.1,accuracy:0.00001)
    let full=fine.settingZoom(1,anchor:0.5)
    XCTAssertEqual(full.start,0)
    XCTAssertEqual(full.span,2257)
    XCTAssertEqual(initial.magnifying(delta:.nan,anchor:0.5),initial)
    XCTAssertEqual(initial.scrolling(delta:10,width:0),initial)
  }
  func testDeletingFocusedRangeKeepsOtherReferencesAndSourceTimes() {
    let initial=StudioTimelineState().adding(start:1,end:5).adding(start:8,end:12).adding(start:14,end:18)
    let next=initial.removing(id:initial.ranges[1].id)
    XCTAssertEqual(next.ranges,[initial.ranges[0],initial.ranges[2]])
    XCTAssertEqual(initial.removing(id:"missing"),initial)
  }
  @MainActor func testNativeKeysConsumeTransportAndDeletionButLeaveTextEditingAlone() throws {
    let window=NSWindow(contentRect:NSRect(x:0,y:0,width:500,height:300),styleMask:[.titled],backing:.buffered,defer:false)
    window.isReleasedWhenClosed=false
    defer { window.close() }
    let view=StudioTimelineInputView(frame:NSRect(x:0,y:0,width:500,height:200))
    window.contentView?.addSubview(view)
    var spaces=0,deletes=0
    view.onSpace={ spaces+=1 };view.onDelete={ deletes+=1;return true }
    func key(_ code:UInt16,_ text:String,flags:NSEvent.ModifierFlags=[],repeatKey:Bool=false) throws -> NSEvent {
      try XCTUnwrap(NSEvent.keyEvent(with:.keyDown,location:.zero,modifierFlags:flags,timestamp:0,
        windowNumber:window.windowNumber,context:nil,characters:text,charactersIgnoringModifiers:text,isARepeat:repeatKey,keyCode:code))
    }
    XCTAssertNil(view.handle(try key(49," ")))
    XCTAssertEqual(spaces,1)
    XCTAssertNil(view.handle(try key(49," ",repeatKey:true)))
    XCTAssertEqual(spaces,1)
    XCTAssertNil(view.handle(try key(51,"\u{7f}")))
    XCTAssertNil(view.handle(try key(117,"\u{f728}")))
    XCTAssertEqual(deletes,2)
    let modified=try key(51,"\u{7f}",flags:.command)
    XCTAssertTrue(view.handle(modified) === modified)
    let text=NSTextView(frame:NSRect(x:0,y:220,width:400,height:60))
    window.contentView?.addSubview(text);XCTAssertTrue(window.makeFirstResponder(text))
    let space=try key(49," "),delete=try key(51,"\u{7f}")
    XCTAssertTrue(view.handle(space) === space)
    XCTAssertTrue(view.handle(delete) === delete)
    XCTAssertEqual(spaces,1);XCTAssertEqual(deletes,2)
    view.stopMonitoring()
  }

  @MainActor func testNativeGestureRoutingIsPointerAnchoredAndScopedToTimeline() {
    let window=NSWindow(contentRect:NSRect(x:0,y:0,width:800,height:500),styleMask:[.titled],backing:.buffered,defer:false)
    window.isReleasedWhenClosed=false;defer { window.close() }
    let view=StudioTimelineInputView(frame:NSRect(x:100,y:100,width:600,height:200))
    window.contentView?.addSubview(view)
    var viewport=StudioTimelineViewport(duration:120,start:20,zoom:4)
    view.onMagnify={ delta,anchor in viewport=viewport.magnifying(delta:delta,anchor:anchor) }
    view.onScroll={ delta,width in viewport=viewport.scrolling(delta:delta,width:width) }
    let event=StudioGestureTestEvent();event.targetWindow=window;event.point=NSPoint(x:550,y:150)
    event.magnify=0.2
    let anchorTime=viewport.start+viewport.span*0.75
    XCTAssertNil(view.handle(event))
    XCTAssertEqual(viewport.start+viewport.span*0.75,anchorTime,accuracy:0.00001)
    event.kind = .scrollWheel;event.testDeltaX = -100
    let oldStart=viewport.start,span=viewport.span
    XCTAssertNil(view.handle(event))
    XCTAssertEqual(viewport.start,oldStart+100/600*span,accuracy:0.00001)
    let after=viewport;event.point=NSPoint(x:30,y:30)
    XCTAssertTrue(view.handle(event) === event);XCTAssertEqual(viewport,after)
    event.point=NSPoint(x:550,y:150);event.testDeltaX=0;event.testDeltaY=20
    XCTAssertTrue(view.handle(event) === event)
    event.testDeltaY=0;event.legacyDeltaX = -2;event.precise=false
    XCTAssertNil(view.handle(event))
    XCTAssertEqual(viewport.start,after.start+24/600*after.span,accuracy:0.00001)
    view.stopMonitoring()
  }

  func testFrameClockStepsRationalRatesAndClampsToSourceFrames() {
    for step in [CMTime(value:1,timescale:24),CMTime(value:1,timescale:25),CMTime(value:1001,timescale:30000)] {
      let clock=StudioFrameClock(step:step)
      let duration=clock.seconds*300
      var cursor=0.0
      for _ in 0..<200 { cursor=clock.stepping(cursor,by:1,duration:duration) }
      XCTAssertEqual(cursor,clock.seconds*200,accuracy:0.0000001)
      XCTAssertEqual(clock.time(cursor),CMTimeMultiply(step,multiplier:200))
      for _ in 0..<200 { cursor=clock.stepping(cursor,by:-1,duration:duration) }
      XCTAssertEqual(cursor,0,accuracy:0.0000001)
      XCTAssertEqual(clock.stepping(0,by:-1,duration:duration),0)
      XCTAssertEqual(clock.stepping(duration,by:1,duration:duration),clock.seconds*299,accuracy:0.0000001)
      XCTAssertEqual(clock.timecode(clock.seconds*31),step.timescale == 24 ? "00:00:01:07" : step.timescale == 25 ? "00:00:01:06" : "00:00:01:01")
    }
  }
  func testInOutIncludesCurrentOutFrameAndCanCreateASingleFrameRange() throws {
    let clock=StudioFrameClock(step:CMTime(value:1,timescale:25))
    let range=try XCTUnwrap(clock.markedRange(inPoint:2,outPoint:5,duration:10))
    XCTAssertEqual(range.lowerBound,2,accuracy:0.000001)
    XCTAssertEqual(range.upperBound,5.04,accuracy:0.000001)
    let one=try XCTUnwrap(clock.markedRange(inPoint:2,outPoint:2,duration:10))
    XCTAssertEqual(one.upperBound-one.lowerBound,0.04,accuracy:0.000001)
    XCTAssertEqual(StudioTimelineState().adding(start:one.lowerBound,end:one.upperBound).ranges.count,1)
    XCTAssertNil(clock.markedRange(inPoint:3,outPoint:2,duration:10))
    XCTAssertEqual(clock.markedRange(inPoint:9,outPoint:10,duration:10)?.upperBound,10)
  }
  func testMarqueeSelectsOnlyIntersectingVisibleRangesAndBatchDeletesThem() {
    let state=StudioTimelineState().adding(start:1,end:4).adding(start:5,end:8).adding(start:12,end:15)
    let ids=StudioTimelineSelection.intersecting(state.ranges,rect:CGRect(x:30,y:90,width:400,height:50),start:0,span:20,width:1000)
    XCTAssertEqual(ids,Set(state.ranges.prefix(2).map(\.id)))
    XCTAssertEqual(state.removing(ids:ids).ranges,[state.ranges[2]])
    XCTAssertTrue(StudioTimelineSelection.intersecting(state.ranges,rect:CGRect(x:0,y:0,width:1000,height:90),start:0,span:20,width:1000).isEmpty)
    let clipped=StudioTimelineSelection.intersecting(state.ranges,rect:CGRect(x:0,y:99,width:100,height:36),start:13,span:7,width:700)
    XCTAssertEqual(clipped,[state.ranges[2].id])
    XCTAssertEqual(state.removing(ids:[]),state)
  }
  @MainActor func testTimelineKeysSupportRepeatedFramesAndProtectBrowserAndTextFocus() throws {
    let window=NSWindow(contentRect:NSRect(x:0,y:0,width:600,height:400),styleMask:[.titled],backing:.buffered,defer:false)
    window.isReleasedWhenClosed=false;defer { window.close() }
    let view=StudioTimelineInputView(frame:NSRect(x:0,y:0,width:600,height:200))
    window.contentView?.addSubview(view)
    let controller=StudioTimelineInputController();controller.view=view;controller.focus()
    var commands=[String](),deletes=0
    view.onCommand={ commands.append($0);return true };view.onDelete={ deletes+=1;return true }
    func key(_ code:UInt16,_ text:String,repeatKey:Bool=false) throws -> NSEvent {
      try XCTUnwrap(NSEvent.keyEvent(with:.keyDown,location:.zero,modifierFlags:[],timestamp:0,
        windowNumber:window.windowNumber,context:nil,characters:text,charactersIgnoringModifiers:text,isARepeat:repeatKey,keyCode:code))
    }
    for (code,text) in [(UInt16(34),"i"),(31,"o"),(123,""),(124,"")] { XCTAssertNil(view.handle(try key(code,text))) }
    XCTAssertNil(view.handle(try key(124,"",repeatKey:true)))
    XCTAssertNil(view.handle(try key(34,"i",repeatKey:true)))
    XCTAssertEqual(commands,["in","out","left","right","right"])
    let outside=try XCTUnwrap(NSEvent.mouseEvent(with:.leftMouseDown,location:NSPoint(x:20,y:300),modifierFlags:[],timestamp:0,windowNumber:window.windowNumber,context:nil,eventNumber:1,clickCount:1,pressure:1))
    XCTAssertTrue(view.handle(outside) === outside)
    let delete=try key(51,"\u{7f}")
    XCTAssertTrue(view.handle(delete) === delete);XCTAssertEqual(deletes,0)
    controller.focus();XCTAssertNil(view.handle(delete));XCTAssertEqual(deletes,1)
    for flags:NSEvent.ModifierFlags in [.command,.shift,[]] {
      let pointer=try XCTUnwrap(NSEvent.mouseEvent(with:.leftMouseDown,location:NSPoint(x:20,y:100),modifierFlags:flags,timestamp:0,windowNumber:window.windowNumber,context:nil,eventNumber:1,clickCount:1,pressure:1))
      XCTAssertTrue(view.handle(pointer) === pointer)
      XCTAssertEqual(controller.isAdditiveSelection,!flags.isEmpty)
    }
    let table=NSTableView(frame:NSRect(x:0,y:210,width:200,height:100));table.addTableColumn(NSTableColumn(identifier:NSUserInterfaceItemIdentifier("media")));window.contentView?.addSubview(table)
    XCTAssertTrue(window.makeFirstResponder(table));XCTAssertTrue(window.firstResponder === table,"Actual responder: \(String(describing:window.firstResponder))")
    XCTAssertTrue(view.handle(delete) === delete)
    let text=NSTextView(frame:NSRect(x:220,y:210,width:200,height:100));window.contentView?.addSubview(text)
    XCTAssertTrue(window.makeFirstResponder(text))
    for (code,value) in [(UInt16(34),"i"),(31,"o"),(123,""),(124,"")] {
      let event=try key(code,value);XCTAssertTrue(view.handle(event) === event)
    }
    XCTAssertEqual(commands.count,5)
    view.stopMonitoring()
  }
  @MainActor func testActualVideoFrameClockAndCoalescedScrubbingReachNewestExactFrame() async throws {
    let url=URL(fileURLWithPath:#filePath).deletingLastPathComponent().deletingLastPathComponent()
      .deletingLastPathComponent().deletingLastPathComponent().appendingPathComponent("outputs/qa/video-studio-fixtures/episode-01.mp4")
    guard FileManager.default.fileExists(atPath:url.path) else { throw XCTSkip("Video acceptance fixture required") }
    let clock=await StudioFrameClock.load(source:url)
    let player=AVPlayer(url:url);player.isMuted=true
    let ready=await player.seek(to:.zero,toleranceBefore:.zero,toleranceAfter:.zero)
    XCTAssertTrue(ready)
    let scrubber=StudioScrubber()
    for frame in 1...120 { scrubber.seek(player,to:clock.time(Double(frame)*clock.seconds),exact:frame == 120) }
    XCTAssertEqual(scrubber.issuedSeeks,1)
    for _ in 0..<200 where scrubber.isSeeking { try await Task.sleep(for:.milliseconds(10)) }
    XCTAssertFalse(scrubber.isSeeking);XCTAssertEqual(scrubber.issuedSeeks,2)
    XCTAssertEqual(player.currentTime().seconds,120*clock.seconds,accuracy:0.000001)
    for _ in 0..<5 {
      let target=clock.stepping(player.currentTime().seconds,by:-1,duration:15)
      scrubber.seek(player,to:clock.time(target),exact:true)
      for _ in 0..<100 where scrubber.isSeeking { try await Task.sleep(for:.milliseconds(10)) }
      XCTAssertEqual(player.currentTime().seconds,target,accuracy:0.000001)
    }
    scrubber.seek(player,to:clock.time(2),exact:false)
    scrubber.seek(player,to:clock.time(7),exact:true)
    scrubber.cancel();scrubber.seek(player,to:clock.time(4),exact:true)
    for _ in 0..<100 where scrubber.isSeeking { try await Task.sleep(for:.milliseconds(10)) }
    XCTAssertEqual(player.currentTime().seconds,clock.time(4).seconds,accuracy:0.000001)
    player.pause();player.replaceCurrentItem(with:nil)
  }

}


@MainActor private final class StudioGestureTestEvent:NSEvent {
  var kind:NSEvent.EventType = .magnify
  var targetWindow:NSWindow?
  var point=NSPoint.zero
  var magnify:CGFloat=0
  var testDeltaX:CGFloat=0
  var testDeltaY:CGFloat=0
  var legacyDeltaX:CGFloat=0
  var precise=true
  override var type:NSEvent.EventType { kind }
  override var window:NSWindow? { targetWindow }
  override var locationInWindow:NSPoint { point }
  override var magnification:CGFloat { magnify }
  override var scrollingDeltaX:CGFloat { testDeltaX }
  override var scrollingDeltaY:CGFloat { testDeltaY }
  override var deltaX:CGFloat { legacyDeltaX }
  override var deltaY:CGFloat { 0 }
  override var hasPreciseScrollingDeltas:Bool { precise }
  override var modifierFlags:NSEvent.ModifierFlags { [] }
}
