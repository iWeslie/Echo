import AVFoundation
import AVKit
import SwiftUI

/// System colors remain adaptive to accent, dark appearance and increased contrast.
enum AppSurface {
  static let canvas = Color(nsColor: .windowBackgroundColor)
  static let content = Color(nsColor: .controlBackgroundColor)
  static let separator = Color(nsColor: .separatorColor)
  static let field = Color(nsColor: .textBackgroundColor)
}

extension View {
  /// Bordered surface for multi-line text input, matching AppKit text views.
  func fieldSurface(cornerRadius: CGFloat = 12) -> some View {
    background(AppSurface.field, in: RoundedRectangle(cornerRadius: cornerRadius))
      .overlay {
        RoundedRectangle(cornerRadius: cornerRadius).strokeBorder(AppSurface.separator, lineWidth: 1)
      }
  }
}

struct SettingsCategory: Identifiable {
  let id: String
  let title: String
  let icon: String
  let color: Color
  let detail: String
  static let all: [Self] = [
    .init(id:"general",title:"通用",icon:"gearshape",color:.gray,detail:"外观、启动方式与音频设备。"),
    .init(id:"dictation",title:"听写",icon:"waveform",color:.blue,detail:"快捷键、文字整理与输入方式。"),
    .init(id:"models",title:"本地模型",icon:"square.stack.3d.up.fill",color:.purple,detail:"管理这台 Mac 使用的语音与语言模型。"),
    .init(id:"conversation",title:"语音对话",icon:"bubble.left.and.bubble.right.fill",color:.green,detail:"声音、对话方式与本地回复。"),
    .init(id:"privacy",title:"隐私与权限",icon:"hand.raised.fill",color:.indigo,detail:"查看系统权限和本地数据。"),
    .init(id:"debug",title:"调试模式",icon:"ladybug.fill",color:.orange,detail:"集中记录听写、性能与运行问题。"),
    .init(id:"advanced",title:"高级",icon:"slider.horizontal.3",color:.gray,detail:"机器人连接、诊断与项目存储。"),
  ]
}

struct SettingsSymbol: View {
  let name: String
  var color: Color = .accentColor
  var size: CGFloat = 24
  var body: some View {
    Image(systemName:name).font(.system(size:size*0.54,weight:.semibold))
      .foregroundStyle(.white).frame(width:size,height:size)
      .background(color,in:RoundedRectangle(cornerRadius:size*0.23))
      .accessibilityHidden(true)
  }
}

struct SettingsPaneHeading: View {
  let title: String
  let subtitle: String
  let icon: String
  var color: Color = .accentColor
  var body: some View {
    HStack(alignment:.center,spacing:14) {
      SettingsSymbol(name:icon,color:color,size:44)
      VStack(alignment:.leading,spacing:5) {
        Text(title).font(.system(size:20,weight:.semibold))
        Text(subtitle).font(.callout).foregroundStyle(.secondary)
          .fixedSize(horizontal:false,vertical:true)
      }
      Spacer(minLength:0)
    }.padding(.horizontal,28).padding(.top,27).padding(.bottom,8)
  }
}

struct PaneSectionHeading<Trailing:View>: View {
  let title: String
  var subtitle = ""
  @ViewBuilder var trailing: Trailing
  var body: some View {
    HStack(alignment:.center,spacing:12) {
      VStack(alignment:.leading,spacing:4) {
        Text(title).font(.headline).lineLimit(1)
        if !subtitle.isEmpty { Text(subtitle).font(.caption).foregroundStyle(.secondary).lineLimit(2) }
      }
      Spacer(minLength:8)
      trailing
    }
  }
}
extension PaneSectionHeading where Trailing == EmptyView {
  init(_ title:String,subtitle:String="") { self.title=title;self.subtitle=subtitle;trailing=EmptyView() }
}

@MainActor private final class StudioThumbnailLoader {
  static let shared=StudioThumbnailLoader()
  private let cache=NSCache<NSURL,NSImage>()
  private var active=0
  private var waiting:[CheckedContinuation<Void,Never>]=[]
  private init() { cache.countLimit=64;cache.totalCostLimit=8*1024*1024 }
  private func acquire() async {
    if active < 2 { active+=1;return }
    await withCheckedContinuation { waiting.append($0) }
  }
  private func release() {
    if waiting.isEmpty { active-=1 } else { waiting.removeFirst().resume() }
  }
  func image(_ url:URL) async -> NSImage? {
    if let image=cache.object(forKey:url as NSURL) { return image }
    await acquire()
    defer { release() }
    guard !Task.isCancelled else { return nil }
    let generator=AVAssetImageGenerator(asset:AVURLAsset(url:url))
    generator.appliesPreferredTrackTransform=true
    generator.maximumSize=CGSize(width:180,height:120)
    guard let result=try? await generator.image(at:.zero),!Task.isCancelled else { return nil }
    let image=NSImage(cgImage:result.image,size:.zero)
    cache.setObject(image,forKey:url as NSURL,cost:result.image.width*result.image.height*4)
    return image
  }
}

struct StudioThumbnail: View {
  let url: URL
  var width: CGFloat = 54
  var fallbackIcon = "film"
  @State private var image: NSImage?
  var body: some View {
    ZStack {
      RoundedRectangle(cornerRadius:5).fill(.quaternary)
      if let image {
        Image(nsImage:image).resizable().scaledToFill()
      } else { Image(systemName:fallbackIcon).foregroundStyle(.secondary) }
    }.frame(width:width,height:width*0.66).clipped()
      .clipShape(RoundedRectangle(cornerRadius:5)).accessibilityHidden(true)
      .task(id:url) {
        image=nil
        if fallbackIcon == "film" { image=await StudioThumbnailLoader.shared.image(url) }
      }
  }
}

struct StudioClipBrowser: View {
  let clips: [Clip]
  let mediaNames: [String:String]
  @Binding var selection: String?
  let play: (Clip) -> Void
  let accept: (Clip) -> Void
  let reject: (Clip) -> Void
  let edit: (Clip) -> Void
  let seed: (Clip) -> Void
  private var current: Clip? { clips.first { $0.id == selection } }
  var body: some View {
    List(selection:$selection) {
      ForEach(clips) { clip in
        HStack(alignment:.top,spacing:10) {
          Image(systemName:clip.seed == 1 ? "pin.fill" : clip.status == "accepted" ? "checkmark.circle.fill" : "waveform")
            .foregroundStyle(clip.status == "accepted" ? Color.green : .secondary)
            .frame(width:16).padding(.top,2)
          VStack(alignment:.leading,spacing:6) {
            Text(clip.text.isEmpty ? "待校对片段" : clip.text).lineLimit(2)
            Text(mediaNames[clip.media_id] ?? "素材").font(.caption).foregroundStyle(.secondary).lineLimit(1)
            HStack(spacing:5) {
              Text(String(format:"%02d:%02d",clip.start_ms/60000,(clip.start_ms/1000)%60))
              Text("·")
              Text(String(format:"%.1f 秒",clip.dur_s))
              Spacer(minLength:4)
              if clip.score != 0 { Text(String(format:"匹配 %.2f",clip.score)) }
            }.font(.caption2).monospacedDigit().foregroundStyle(.tertiary)
          }
        }.padding(.vertical,7).tag(clip.id)
          .contextMenu {
            Button("播放片段") { play(clip) }
            Button("接受") { accept(clip) }
            Button("拒绝") { reject(clip) }
            Divider()
            Button("编辑文字与裁剪…") { edit(clip) }
            Button(clip.seed == 1 ? "取消目标声音" : "设为目标声音") { seed(clip) }
          }
      }
    }.listStyle(.inset(alternatesRowBackgrounds:false))
      .overlay {
        if clips.isEmpty {
          ContentUnavailableView("没有待核对片段",systemImage:"checklist",
            description:Text("选取目标声音并分析系列，或调整筛选条件。"))
        }
      }
      .onKeyPress(.space) { if let current { play(current);return .handled };return .ignored }
      .onKeyPress(.return) { if let current { edit(current);return .handled };return .ignored }
      .onKeyPress("a") { if let current { accept(current);return .handled };return .ignored }
      .onKeyPress("r") { if let current { reject(current);return .handled };return .ignored }
  }
}

/// Direct AppKit ownership avoids the SwiftUI VideoPlayer subclass bridge during window recreation.
struct NativeVideoPlayer: NSViewRepresentable {
  let player: AVPlayer
  var showsControls = true
  func makeNSView(context:Context) -> AVPlayerView {
    let view=AVPlayerView()
    view.controlsStyle = showsControls ? .floating : .none
    view.videoGravity = .resizeAspect
    view.player=player
    return view
  }
  func updateNSView(_ view:AVPlayerView,context:Context) {
    if view.player !== player { view.player=player }
    view.controlsStyle = showsControls ? .floating : .none
  }
  static func dismantleNSView(_ view:AVPlayerView,coordinator:()) { view.player=nil }
}
