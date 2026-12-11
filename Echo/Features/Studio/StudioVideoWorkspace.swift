import AVKit
import SwiftUI

struct VideoStudioStatus: Decodable, Sendable {
  struct Cue: Decodable, Sendable, Identifiable {
    var id: String { "\(start)-\(end)-\(text)" }
    let start: Double
    let end: Double
    let text: String
    let confidence: Double?
    let source: String?
  }
  let prepared: Bool
  let proxy: Bool
  let analyzed: Bool
  let roi: [Double]
  let subtitle_count: Int
  let cues: [Cue]
  let ocr_at: String?
  let subtitle_source: String
  var preview_path: String? = nil
  var preview_mode: String? = nil
}

struct SubtitleRegion: Equatable, Sendable {
  var x = 0.08
  var y = 0.72
  var width = 0.84
  var height = 0.23
  var values: [Double] { [x, y, width, height] }
  init(_ values: [Double] = [0.08, 0.72, 0.84, 0.23]) {
    if values.count == 4 { x = values[0]; y = values[1]; width = values[2]; height = values[3] }
  }
  func moved(dx: Double, dy: Double) -> Self {
    Self([max(0,min(1-width,x+dx)), max(0,min(1-height,y+dy)), width,height])
  }
  func resized(dx: Double, dy: Double) -> Self {
    Self([x,y,max(0.03,min(1-x,width+dx)),max(0.03,min(1-y,height+dy))])
  }
  static func videoRect(in size: CGSize, aspect: Double) -> CGRect {
    let width = min(size.width, size.height * max(0.01,aspect))
    let height = width / max(0.01,aspect)
    return CGRect(x: (size.width-width)/2, y: (size.height-height)/2, width: width,height: height)
  }
}

/// A single source of playback time: video controls, filmstrip and waveform share this player.
struct StudioVideoPane: View {
  let player: AVPlayer
  let source: URL
  @Binding var region: SubtitleRegion
  @Binding var editingRegion: Bool
  let cues: [VideoStudioStatus.Cue]
  var cueSource = "frame-ocr"
  var onRegionFinish: () -> Void = {}
  var visibleStart: Double = 0
  var visibleEnd: Double? = nil
  var preferredHeight: CGFloat = 260
  var showsFilmstrip = true
  var fillsAvailableHeight = false
  var showsControls = false
  @State private var aspect = 16.0/9
  @State private var moveOrigin: SubtitleRegion?
  @State private var resizeOrigin: SubtitleRegion?
  @State private var currentTime = 0.0
  @State private var previewError: String?
  private var subtitle: String {
    cues.first { $0.start <= currentTime && $0.end > currentTime }?.text ?? ""
  }
  var body: some View {
    VStack(spacing: 8) {
      GeometryReader { geometry in
        let video = SubtitleRegion.videoRect(in: geometry.size, aspect: aspect)
        ZStack {
          Color.black
          StudioVideoSurface(player:player)
          if editingRegion {
            Rectangle().fill(.black.opacity(0.15)).allowsHitTesting(false)
            Rectangle().strokeBorder(.yellow, style: StrokeStyle(lineWidth: 2, dash: [6,3]))
              .background(.yellow.opacity(0.06))
              .frame(width: video.width*region.width,height: video.height*region.height)
              .overlay(alignment: .topLeading) {
                Text("字幕识别区域").font(.caption2.weight(.medium)).padding(4)
                  .background(.black.opacity(0.65)).foregroundStyle(.yellow).offset(y:-23)
                  .allowsHitTesting(false)
              }
              .overlay(alignment: .bottomTrailing) {
                Image(systemName: "arrow.up.left.and.arrow.down.right")
                  .font(.system(size: 11,weight: .bold)).padding(6)
                  .foregroundStyle(.black).background(.yellow,in: RoundedRectangle(cornerRadius: 4))
                  .gesture(DragGesture(minimumDistance: 0).onChanged { value in
                    if resizeOrigin == nil { resizeOrigin = region }
                    region = (resizeOrigin ?? region).resized(
                      dx:value.translation.width/video.width,dy:value.translation.height/video.height)
                  }.onEnded { _ in resizeOrigin = nil })
                  .accessibilityLabel("调整字幕识别框大小").help("拖动调整字幕识别框大小")
              }
              .position(x:video.minX+video.width*(region.x+region.width/2),
                        y:video.minY+video.height*(region.y+region.height/2))
              .gesture(DragGesture(minimumDistance: 1).onChanged { value in
                if moveOrigin == nil { moveOrigin = region }
                region = (moveOrigin ?? region).moved(
                  dx:value.translation.width/video.width,dy:value.translation.height/video.height)
              }.onEnded { _ in moveOrigin = nil })
              .accessibilityLabel("字幕识别框，拖动移动，右下角缩放")
          }
          if let previewError {
            Label(previewError, systemImage:"exclamationmark.triangle").font(.callout)
              .padding().background(.regularMaterial,in:RoundedRectangle(cornerRadius:8))
          }
        }.clipShape(RoundedRectangle(cornerRadius:8))
      }.frame(minHeight:fillsAvailableHeight ? 120 : preferredHeight,
              maxHeight:fillsAvailableHeight ? .infinity : preferredHeight)
      if editingRegion {
        HStack {
          Label("只显示一个识别框 · 拖动移动，右下角缩放",systemImage:"viewfinder")
          Spacer()
          Button("还原字幕区域") { region = SubtitleRegion() }
          Button("完成") { onRegionFinish();editingRegion = false }
        }.font(.caption).foregroundStyle(.secondary)
      } else if !subtitle.isEmpty {
        HStack(alignment:.top) {
          Label(cueSource == "frame-ocr" ? "画面字幕" : "文字字幕",systemImage:"text.viewfinder").font(.caption).foregroundStyle(.secondary)
          Text(subtitle).font(.callout).textSelection(.enabled)
          Spacer(minLength:0)
        }.padding(.horizontal,4)
      }
      if showsFilmstrip { StudioFilmstrip(source:source,player:player,start:visibleStart,end:visibleEnd) }
    }
    .task(id:source) {
      previewError = nil
      do {
        let asset=AVURLAsset(url:source)
        if let track=try await asset.loadTracks(withMediaType:.video).first {
          let size=try await track.load(.naturalSize)
          let transform=try await track.load(.preferredTransform)
          let rect=CGRect(origin:.zero,size:size).applying(transform)
          aspect=abs(rect.width)/max(1,abs(rect.height))
        }
      } catch { previewError = String(localized: "原始格式无法预览，请先准备视频生成兼容代理。") }
    }
    .onReceive(Timer.publish(every:0.1,on:.main,in:.common).autoconnect()) { _ in
      let seconds=player.currentTime().seconds
      if seconds.isFinite { currentTime=seconds }
      if player.currentItem?.status == .failed { previewError = String(localized: "此格式需要代理预览，请先准备视频。") }
    }
  }
}

struct StudioFilmstrip: View {
  let source: URL
  let player: AVPlayer
  var start: Double = 0
  var end: Double? = nil
  @State private var frames: [(Double,NSImage)] = []
  var body: some View {
    GeometryReader { geometry in
      HStack(spacing:2) {
        ForEach(Array(frames.enumerated()),id:\.offset) { _,frame in
          Button {
            player.seek(to:CMTime(seconds:frame.0,preferredTimescale:16000),
                        toleranceBefore:.zero,toleranceAfter:.zero)
          } label: {
            Image(nsImage:frame.1).resizable().scaledToFill()
              .frame(width:max(1,(geometry.size.width-14)/8),height:44).clipped()
              .overlay(alignment:.bottomLeading) {
                Text(String(format:"%02d:%02d",Int(frame.0)/60,Int(frame.0)%60))
                  .font(.system(size:8,design:.monospaced)).padding(2)
                  .background(.black.opacity(0.65)).foregroundStyle(.white)
              }
          }.buttonStyle(.plain).help("跳转到 \(Int(frame.0)) 秒")
            .accessibilityLabel("跳转到 \(Int(frame.0)) 秒")
        }
      }.clipShape(RoundedRectangle(cornerRadius:4))
    }.frame(height:44)
      .task(id:"\(source.path)-\(start)-\(end ?? -1)") {
        try? await Task.sleep(for:.milliseconds(100))
        guard !Task.isCancelled else { return }
        frames=[]
        let asset=AVURLAsset(url:source)
        guard let duration=try? await asset.load(.duration).seconds, duration.isFinite,duration>0 else { return }
        let generator=AVAssetImageGenerator(asset:asset)
        generator.appliesPreferredTrackTransform=true
        generator.maximumSize=CGSize(width:200,height:112)
        generator.requestedTimeToleranceBefore=CMTime(seconds:0.15,preferredTimescale:600)
        generator.requestedTimeToleranceAfter=CMTime(seconds:0.15,preferredTimescale:600)
        for index in 0..<8 {
          guard !Task.isCancelled else { generator.cancelAllCGImageGeneration();return }
          let begin=max(0,min(start,duration))
          let finish=max(begin,min(end ?? duration,duration))
          let seconds=begin+Double(index)*(finish-begin)/8
          if let result=try? await generator.image(at:CMTime(seconds:seconds,preferredTimescale:600)) {
            guard !Task.isCancelled else { return }
            frames.append((seconds,NSImage(cgImage:result.image,size:.zero)))
          }
        }
      }
  }
}


/// A passive video layer has no controls, intrinsic-size KVO or Auto Layout dependencies.
/// Its layer follows the hosting view without invalidating window constraints during resize.
struct StudioVideoSurface: NSViewRepresentable {
  let player:AVPlayer
  func makeNSView(context:Context) -> StudioVideoSurfaceView {
    let view=StudioVideoSurfaceView();view.videoLayer.player=player;return view
  }
  func updateNSView(_ view:StudioVideoSurfaceView,context:Context) {
    if view.videoLayer.player !== player { view.videoLayer.player=player }
  }
  static func dismantleNSView(_ view:StudioVideoSurfaceView,coordinator:()) { view.videoLayer.player=nil }
}
final class StudioVideoSurfaceView:NSView {
  let videoLayer=AVPlayerLayer()
  override init(frame:NSRect) {
    super.init(frame:frame)
    wantsLayer=true
    videoLayer.videoGravity = .resizeAspect
    layer?.addSublayer(videoLayer)
  }
  convenience init() { self.init(frame:.zero) }
  required init?(coder:NSCoder) { fatalError("init(coder:) has not been implemented") }
  override var intrinsicContentSize:NSSize { NSSize(width:NSView.noIntrinsicMetric,height:NSView.noIntrinsicMetric) }
  override func layout() {
    super.layout()
    CATransaction.begin();CATransaction.setDisableActions(true)
    if videoLayer.frame != bounds { videoLayer.frame=bounds }
    CATransaction.commit()
  }
}
