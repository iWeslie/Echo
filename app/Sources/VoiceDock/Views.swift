import AVKit
import AppKit
import Charts
import SwiftUI

extension Color {
  static let dockAccent = Color(red: 0.19, green: 0.48, blue: 0.43)
  static let dockSecondary = Color(nsColor: .secondaryLabelColor)
  static let dockCard = Color(nsColor: .controlBackgroundColor)
}
struct Panel<Content: View>: View {
  var padding: CGFloat = 22
  @ViewBuilder var content: Content
  var body: some View {
    content.padding(padding).frame(maxWidth: .infinity, alignment: .leading).background(
      Color.dockCard, in: RoundedRectangle(cornerRadius: 16)
    ).overlay(RoundedRectangle(cornerRadius: 16).stroke(.primary.opacity(0.065), lineWidth: 1))
  }
}
struct SectionLabel: View {
  let title: String
  var detail: String = ""
  var body: some View {
    HStack {
      Text(title).font(.system(size: 16, weight: .semibold))
      Spacer()
      if !detail.isEmpty { Text(detail).font(.system(size: 11)).foregroundStyle(.secondary) }
    }
  }
}
struct EmptyState: View {
  let icon: String
  let title: String
  let detail: String
  var body: some View {
    VStack(spacing: 12) {
      Image(systemName: icon).font(.system(size: 32, weight: .ultraLight)).foregroundStyle(
        Color.dockAccent)
      Text(title).font(.system(size: 16, weight: .medium))
      Text(detail).font(.system(size: 12)).foregroundStyle(.secondary).multilineTextAlignment(
        .center
      ).lineSpacing(5).frame(maxWidth: 400)
    }.frame(maxWidth: .infinity).padding(.vertical, 45)
  }
}
struct MetricTile: View {
  let label: String
  let value: String
  var suffix: String = ""
  var body: some View {
    VStack(alignment: .leading, spacing: 12) {
      Text(label).font(.system(size: 11)).foregroundStyle(.secondary)
      HStack(alignment: .firstTextBaseline, spacing: 5) {
        Text(value).font(.system(size: 29, weight: .light, design: .rounded)).monospacedDigit()
        Text(suffix).font(.system(size: 11)).foregroundStyle(.secondary)
      }
    }.frame(maxWidth: .infinity, alignment: .leading)
  }
}

struct RootView: View {
  @EnvironmentObject var store: AppState
  @EnvironmentObject var engine: EngineClient
  @EnvironmentObject var permissions: PermissionsCenter
  var body: some View {
    NavigationSplitView {
      VStack(alignment: .leading, spacing: 0) {
        HStack(spacing: 11) {
          Image(systemName: "waveform.path").font(.system(size: 24, weight: .light))
            .foregroundStyle(Color.dockAccent)
          Text("VoiceDock").font(.system(size: 20, weight: .semibold, design: .rounded))
        }.padding(.horizontal, 22).padding(.top, 27).padding(.bottom, 34)
        Text("工作空间").font(.system(size: 10, weight: .medium)).foregroundStyle(.tertiary).padding(
          .leading, 23
        ).padding(.bottom, 10)
        ForEach(Page.allCases) { page in
          Button {
            store.page = page
          } label: {
            HStack(spacing: 13) {
              Image(systemName: page.icon).font(.system(size: 16, weight: .regular)).frame(
                width: 19)
              Text(page.rawValue).font(
                .system(size: 13, weight: store.page == page ? .semibold : .regular))
              Spacer()
              if store.page == page { Circle().fill(Color.dockAccent).frame(width: 5, height: 5) }
            }.foregroundStyle(store.page == page ? Color.dockAccent : Color.primary.opacity(0.72))
              .padding(.horizontal, 14).frame(height: 41).background(
                store.page == page ? Color.dockAccent.opacity(0.09) : .clear,
                in: RoundedRectangle(cornerRadius: 9))
          }.buttonStyle(.plain).padding(.horizontal, 12).padding(.vertical, 2)
        }
        Spacer()
        VStack(alignment: .leading, spacing: 10) {
          HStack(spacing: 7) {
            Circle().fill(engine.health == nil ? Color.orange : Color.dockAccent).frame(
              width: 6, height: 6)
            Text(engine.health == nil ? "引擎正在启动" : "本地引擎在线").font(
              .system(size: 11, weight: .medium))
          }
          Text("声音留在这里。\n灵感可以去任何地方。").font(.system(size: 10)).lineSpacing(5).foregroundStyle(
            .tertiary)
        }.padding(22)
        Divider().padding(.horizontal, 22)
        HStack {
          Text("APPLE SILICON").font(.system(size: 8, weight: .medium, design: .monospaced))
            .tracking(1.2)
          Spacer()
          Text("0.1").font(.system(size: 9, design: .monospaced))
        }.foregroundStyle(.tertiary).padding(22)
      }.navigationSplitViewColumnWidth(min: 205, ideal: 215, max: 235)
    } detail: {
      VStack(alignment: .leading, spacing: 0) {
        HStack(alignment: .top) {
          VStack(alignment: .leading, spacing: 9) {
            Text(store.page.rawValue).font(.system(size: 29, weight: .semibold))
            Text(store.page.caption).font(.system(size: 12)).foregroundStyle(.secondary)
          }
          Spacer()
          HStack(spacing: 6) {
            Image(systemName: "lock.shield")
            Text("本地优先")
          }.font(.system(size: 10)).foregroundStyle(.secondary).padding(.horizontal, 11).padding(
            .vertical, 7
          ).background(.primary.opacity(0.035), in: Capsule())
        }.padding(.horizontal, 34).padding(.top, 30).padding(.bottom, 27)
        Divider().opacity(0.5)
        ScrollView {
          Group {
            switch store.page {
            case .dictation: DictationView()
            case .studio: StudioView()
            case .voices: VoiceLibraryView()
            case .playground: PlaygroundView()
            case .converse: ConversationView()
            case .dashboard: DashboardView()
            case .settings: SettingsView()
            }
          }.padding(32).frame(maxWidth: 1180, alignment: .topLeading).frame(maxWidth: .infinity)
        }
      }.background(Color(nsColor: .windowBackgroundColor))
    }.tint(.dockAccent)
      .alert(
        "VoiceDock",
        isPresented: Binding(get: { store.error != nil }, set: { if !$0 { store.error = nil } })
      ) {
        Button("知道了") { store.error = nil }
      } message: {
        Text(store.error ?? "")
      }
      .overlay(alignment: .bottomTrailing) {
        if let job = store.activeJob, job.state == "running" {
          HStack {
            ProgressView().controlSize(.small)
            VStack(alignment: .leading) {
              Text(job.message).font(.system(size: 12))
              ProgressView(value: job.progress).frame(width: 180)
            }
          }.padding(16).background(.regularMaterial, in: RoundedRectangle(cornerRadius: 12))
            .padding(22)
        }
      }
  }
}

struct DictationView: View {
  @EnvironmentObject var store: AppState
  @EnvironmentObject var permissions: PermissionsCenter
  @State private var testText = ""
  @State private var query = ""
  var filtered: [HistoryEntry] {
    store.history.filter { query.isEmpty || $0.text.localizedCaseInsensitiveContains(query) }
  }
  var body: some View {
    VStack(spacing: 22) {
      Panel {
        HStack(spacing: 28) {
          VStack(spacing: 15) {
            ZStack {
              Circle().stroke(Color.dockAccent.opacity(0.15), lineWidth: 1).frame(
                width: 102, height: 102)
              Circle().fill(Color.dockAccent.opacity(0.07)).frame(width: 78, height: 78)
              Image(systemName: store.recording ? "waveform" : "mic").font(
                .system(size: 30, weight: .light)
              ).foregroundStyle(Color.dockAccent)
            }
            Text(store.recording ? "正在聆听" : "随时开始").font(.system(size: 11)).foregroundStyle(
              .secondary)
          }.frame(width: 140)
          VStack(alignment: .leading, spacing: 15) {
            Text("按住 Fn，说出你的想法。").font(.system(size: 22, weight: .medium))
            Text("中英混说 · 本地识别 · 直接写入光标所在处").font(.system(size: 12)).foregroundStyle(.secondary)
            HStack(spacing: 8) {
              Text("fn").font(.system(size: 12, weight: .medium, design: .rounded)).frame(
                width: 35, height: 29
              ).background(.primary.opacity(0.04), in: RoundedRectangle(cornerRadius: 6)).overlay(
                RoundedRectangle(cornerRadius: 6).stroke(.primary.opacity(0.1)))
              Text("按住说话，松开完成").font(.system(size: 11)).foregroundStyle(.secondary)
            }
            if store.recording {
              WaveBars(level: store.rms)
            } else {
              HStack(spacing: 8) {
                Image(systemName: "circle.fill").font(.system(size: 5)).foregroundStyle(
                  permissions.microphone && permissions.accessibility && permissions.monitoring
                    ? Color.dockAccent : .orange)
                Text(
                  permissions.microphone && permissions.accessibility && permissions.monitoring
                    ? "权限已就绪" : "完成权限设置后启用全局听写"
                ).font(.system(size: 11)).foregroundStyle(.secondary)
                if !(permissions.microphone && permissions.accessibility && permissions.monitoring)
                {
                  Button("去设置") { store.page = .settings }.font(.system(size: 11)).buttonStyle(
                    .link)
                }
              }
            }
          }
        }.padding(.vertical, 10)
      }
      HStack(alignment: .top, spacing: 20) {
        Panel {
          VStack(alignment: .leading, spacing: 17) {
            SectionLabel(title: "试说一句", detail: "点击输入区后长按 Fn")
            TextEditor(text: $testText).font(.system(size: 15)).scrollContentBackground(.hidden)
              .frame(minHeight: 100).overlay(alignment: .topLeading) {
                if testText.isEmpty {
                  Text("今天我们用 Claude 和 SwiftUI，做一点有意思的东西。").font(.system(size: 14)).foregroundStyle(
                    .tertiary
                  ).padding(.top, 1).padding(.leading, 5).allowsHitTesting(false)
                }
              }
            Divider()
            HStack {
              Text("你也可以直接测试录音与识别").font(.system(size: 10)).foregroundStyle(.secondary)
              Spacer()
              Button(store.recording ? "结束识别" : "测试麦克风") {
                if store.recording {
                  store.endDictation()
                } else {
                  Task { await store.beginDictation(insert: false) }
                }
              }.controlSize(.small)
            }
            if !store.transcript.isEmpty {
              Text(store.transcript).font(.system(size: 13)).textSelection(.enabled)
                .foregroundStyle(Color.dockAccent)
            }
          }
        }
        Panel {
          VStack(alignment: .leading, spacing: 18) {
            SectionLabel(title: "你的词汇")
            Text("专业词汇，让识别更懂你。").font(.system(size: 11)).foregroundStyle(.secondary)
            FlowWords(
              words: store.hotwords.components(separatedBy: ",").map {
                $0.trimmingCharacters(in: .whitespaces)
              })
            Spacer(minLength: 5)
            Button("编辑热词表 →") { store.page = .settings }.buttonStyle(.plain).font(.system(size: 11))
              .foregroundStyle(Color.dockAccent)
          }
        }.frame(width: 260)
      }
      Panel {
        VStack(alignment: .leading, spacing: 18) {
          HStack {
            SectionLabel(title: "最近听写", detail: "\(store.history.count) 条")
            TextField("搜索", text: $query).textFieldStyle(.roundedBorder).frame(width: 160)
          }
          if filtered.isEmpty {
            EmptyState(icon: "text.alignleft", title: "从第一句话开始", detail: "听写记录只保存在本机。你可以随时关闭或清空历史。")
          } else {
            ForEach(filtered.prefix(20)) { entry in
              HStack(alignment: .top, spacing: 14) {
                Image(systemName: "text.bubble").foregroundStyle(.tertiary)
                VStack(alignment: .leading, spacing: 7) {
                  Text(entry.text).font(.system(size: 13)).textSelection(.enabled)
                  Text(
                    "\(entry.app.isEmpty ? "VoiceDock":entry.app)  ·  \(localTimestamp(entry.created_at))"
                  ).font(.system(size: 10)).foregroundStyle(.tertiary)
                }
                Spacer()
                Button {
                  store.insertion.copy(entry.text)
                } label: {
                  Image(systemName: "doc.on.doc")
                }.buttonStyle(.plain).foregroundStyle(.secondary)
              }.padding(.vertical, 9)
              Divider().opacity(0.5)
            }
          }
        }
      }
    }
  }
}
struct FlowWords: View {
  let words: [String]
  var body: some View {
    LazyVGrid(
      columns: [GridItem(.adaptive(minimum: 80), spacing: 7)], alignment: .leading, spacing: 7
    ) {
      ForEach(words.filter { !$0.isEmpty }, id: \.self) { word in
        Text(word).font(.system(size: 10)).lineLimit(1).padding(.horizontal, 9).padding(
          .vertical, 6
        ).frame(maxWidth: .infinity).background(
          .primary.opacity(0.045), in: RoundedRectangle(cornerRadius: 5))
      }
    }
  }
}

struct VoiceLibraryView: View {
  @EnvironmentObject var store: AppState
  @State private var creating = false
  var body: some View {
    VStack(alignment: .leading, spacing: 22) {
      HStack {
        Text("\(store.voices.count) 种声音").font(.system(size: 12)).foregroundStyle(.secondary)
        Spacer()
        Button("导入音色包", systemImage: "square.and.arrow.down") {
          if let file = store.pickFile() {
            Task {
              await store.perform {
                let _: Voice = try await store.engine.call(
                  "/v1/voices", method: "POST", body: ["voicepack": file.path])
                await store.refresh()
              }
            }
          }
        }
        Button("创建音色", systemImage: "plus") { creating = true }.buttonStyle(.borderedProminent)
      }
      if store.voices.isEmpty {
        Panel {
          EmptyState(
            icon: "person.wave.2", title: "把熟悉的声音，留在这里。",
            detail: "导入一段 3–12 秒的干净录音和对应文字，即可建立零样本音色。也可以在工作室中从长素材提取。")
        }
      } else {
        LazyVGrid(columns: [GridItem(.adaptive(minimum: 270))], spacing: 18) {
          ForEach(store.voices) { voice in
            Panel {
              VStack(alignment: .leading, spacing: 20) {
                HStack {
                  ZStack {
                    RoundedRectangle(cornerRadius: 12).fill(Color.dockAccent.opacity(0.08)).frame(
                      width: 48, height: 48)
                    Image(systemName: "waveform").font(.system(size: 21, weight: .light))
                      .foregroundStyle(Color.dockAccent)
                  }
                  Spacer()
                  if store.selectedVoice == voice.id {
                    Label("默认音色", systemImage: "checkmark.circle.fill").font(.system(size: 10))
                      .foregroundStyle(Color.dockAccent)
                  }
                }
                VStack(alignment: .leading, spacing: 7) {
                  Text(voice.name).font(.system(size: 19, weight: .medium))
                  Text("零样本复刻  ·  \(voice.references.first?.duration_s ?? 0,specifier:"%.1f") 秒参考")
                    .font(.system(size: 10)).foregroundStyle(.secondary)
                }
                Text(voice.references.first?.text ?? "").font(.system(size: 12)).foregroundStyle(
                  .secondary
                ).lineLimit(2).frame(minHeight: 34, alignment: .top)
                Divider()
                HStack {
                  Button("试听", systemImage: "play.fill") {
                    store.selectedVoice = voice.id
                    store.page = .playground
                  }.buttonStyle(.plain).foregroundStyle(Color.dockAccent)
                  Spacer()
                  Menu {
                    Button("设为默认") { store.selectedVoice = voice.id }
                    Button("自动评估") {
                      Task {
                        await store.perform {
                          let initial: Job = try await store.engine.call(
                            "/v1/eval/voice", method: "POST", body: ["voice_id": voice.id])
                          try await store.engine.awaitJob(initial) { store.activeJob = $0 }
                          await store.refresh()
                        }
                      }
                    }
                    Button("导出 .voicepack") {
                      Task {
                        await store.perform {
                          let obj = try await store.engine.raw(
                            "/v1/voices/\(voice.id)/export", body: ["usage_ack": true])
                          if let path = obj["path"] as? String {
                            NSWorkspace.shared.activateFileViewerSelecting([
                              URL(fileURLWithPath: path)
                            ])
                          }
                        }
                      }
                    }
                  } label: {
                    Image(systemName: "ellipsis")
                  }.menuStyle(.borderlessButton).frame(width: 25)
                }
              }
            }
          }
        }
      }
    }.sheet(isPresented: $creating) { CreateVoiceSheet() }
  }
}

struct CreateVoiceSheet: View {
  @EnvironmentObject var store: AppState
  @Environment(\.dismiss) var dismiss
  var projectID: String? = nil
  var clip: Clip? = nil
  @State private var recordingSheet = false
  @State private var name = ""
  @State private var path = ""
  @State private var text = ""
  @State private var thirdParty = false
  @State private var ack = false
  @State private var busy = false
  var body: some View {
    VStack(alignment: .leading, spacing: 22) {
      Text("创建一个音色").font(.system(size: 24, weight: .semibold))
      Text("一段清晰的声音，和它说过的话。").font(.system(size: 12)).foregroundStyle(.secondary)
      Form {
        TextField("音色名称", text: $name)
        if clip == nil {
          HStack {
            TextField("参考录音", text: $path)
            Button("选择…") { path = store.pickFile()?.path ?? path }
            Button("录音") { recordingSheet = true }
          }
        } else {
          Text("参考片段：\(clip!.dur_s,specifier:"%.1f") 秒")
        }
        Text("参考文字须与音频逐字一致").foregroundStyle(.secondary)
        TextEditor(text: $text).frame(height: 110)
        Toggle("来自影视剧等第三方素材", isOn: $thirdParty)
        if thirdParty { Toggle("仅限个人、非商业用途；不用于冒充、欺骗或传播", isOn: $ack).font(.system(size: 11)) }
      }.formStyle(.grouped)
      HStack {
        Button("取消") { dismiss() }
        Spacer()
        if busy { ProgressView().controlSize(.small) }
        Button("生成音色") {
          busy = true
          Task {
            await store.perform {
              var body: [String: Any] = [
                "name": name, "text": text, "third_party_media": thirdParty, "usage_ack": ack,
              ]
              if let clip, let projectID {
                body["clip_id"] = clip.id
                body["project_id"] = projectID
              } else {
                body["audio_path"] = path
              }
              let _: Voice = try await store.engine.call("/v1/voices", method: "POST", body: body)
              await store.refresh()
              dismiss()
            }
            busy = false
          }
        }.buttonStyle(.borderedProminent).disabled(
          busy || name.isEmpty || text.isEmpty || (clip == nil && path.isEmpty)
            || (thirdParty && !ack))
      }
    }.padding(30).frame(width: 580).onAppear {
      if let clip {
        text = clip.text
        thirdParty = true
      }
    }.sheet(isPresented: $recordingSheet) {
      RecorderSheet { url, transcript in
        path = url.path
        text = transcript
      }
    }
  }
}

struct PlaygroundView: View {
  @EnvironmentObject var store: AppState
  @State private var text = "你好，欢迎来到 VoiceDock。把想说的话写在这里，让每一个句子，自然地发声。"
  @State private var comparing = false
  @State private var speed: Double = 1
  @State private var volume: Double = 0.8
  var body: some View {
    VStack(spacing: 22) {
      Panel {
        VStack(alignment: .leading, spacing: 20) {
          HStack {
            SectionLabel(title: "让文字发声")
            Picker("音色", selection: $store.selectedVoice) {
              Text("选择音色").tag("")
              ForEach(store.voices) { Text($0.name).tag($0.id) }
            }.labelsHidden().frame(width: 200)
          }
          TextEditor(text: $text).font(.system(size: 18, weight: .regular)).lineSpacing(8)
            .scrollContentBackground(.hidden).frame(height: 170)
          Divider()
          HStack(spacing: 22) {
            HStack {
              Text("语速")
              Slider(value: $speed, in: 0.7...1.3).frame(width: 100)
              Text("\(speed,specifier:"%.1f")×").monospacedDigit()
            }.font(.system(size: 10)).foregroundStyle(.secondary)
            HStack {
              Image(systemName: "speaker.wave.2")
              Slider(value: $volume, in: 0...1).frame(width: 80)
            }
            Spacer()
            Button("A/B 对比") { comparing = true }.disabled(
              store.voices.count < 2 || store.synthesizing)
            Button("导出 WAV", systemImage: "square.and.arrow.up") { store.exportAudio() }.disabled(
              store.audioPath.isEmpty)
            Button(
              store.synthesizing ? "停止" : "开始合成",
              systemImage: store.synthesizing ? "stop.fill" : "play.fill"
            ) {
              if store.synthesizing {
                store.cancelSpeech()
              } else {
                Task { await store.synthesize(text, speed: speed, volume: volume) }
              }
            }.buttonStyle(.borderedProminent).disabled(text.isEmpty)
          }
        }
      }
      Panel {
        HStack {
          MetricTile(
            label: "首包延迟",
            value: store.firstAudio > 0 ? String(format: "%.0f", store.firstAudio) : "—",
            suffix: "ms")
          Divider().frame(height: 45)
          MetricTile(
            label: "实时系数", value: store.rtf > 0 ? String(format: "%.2f", store.rtf) : "—",
            suffix: "RTF")
          Divider().frame(height: 45)
          MetricTile(
            label: "已生成时长",
            value: store.duration > 0 ? String(format: "%.1f", store.duration) : "—", suffix: "秒")
        }
      }
      Panel {
        VStack(alignment: .leading, spacing: 18) {
          SectionLabel(title: "按句合成", detail: "第一句先出声，后面的句子继续生成")
          if store.segments.isEmpty {
            EmptyState(
              icon: "text.line.first.and.arrowtriangle.forward", title: "听见一句，接着一句。",
              detail: "开始合成后，这里会显示真实切句结果与当前生成进度。")
          } else {
            ForEach(Array(store.segments.enumerated()), id: \.offset) { i, segment in
              HStack(alignment: .top, spacing: 14) {
                Text(String(format: "%02d", i + 1)).font(.system(size: 10, design: .monospaced))
                  .foregroundStyle(.tertiary).padding(.top, 3)
                Text(segment).font(.system(size: 14)).foregroundStyle(
                  i == store.playingIndex && store.synthesizing ? Color.dockAccent : .primary)
                Spacer()
                if i < store.playingIndex || !store.synthesizing {
                  Image(systemName: "checkmark").foregroundStyle(Color.dockAccent).font(
                    .system(size: 10))
                }
              }.padding(12).background(
                i == store.playingIndex && store.synthesizing
                  ? Color.dockAccent.opacity(0.06) : .clear, in: RoundedRectangle(cornerRadius: 8))
            }
          }
        }
      }
    }.sheet(isPresented: $comparing) { ABComparisonView(text: text) }
  }
}

struct ConversationView: View {
  @EnvironmentObject var store: AppState
  @State private var text = ""
  var body: some View {
    VStack(spacing: 22) {
      Panel {
        HStack {
          VStack(alignment: .leading, spacing: 8) {
            Label(store.conversationStage, systemImage: store.conversing ? "circle.fill" : "circle")
              .font(.system(size: 12)).foregroundStyle(Color.dockAccent)
            Text("识别与合成在本机运行，回复由 Claude 生成。").font(.system(size: 11)).foregroundStyle(.secondary)
          }
          Spacer()
          Picker("音色", selection: $store.selectedVoice) {
            Text("选择音色").tag("")
            ForEach(store.voices) { Text($0.name).tag($0.id) }
          }.frame(width: 200)
          Button(store.conversing ? "结束对话" : "开始对话") {
            if store.conversing {
              store.stopConversation()
            } else {
              Task { await store.startConversation() }
            }
          }.buttonStyle(.borderedProminent)
        }
      }
      Panel {
        VStack(alignment: .leading, spacing: 22) {
          if store.conversation.isEmpty {
            EmptyState(
              icon: "bubble.left.and.waveform.and.bubble.right", title: "开始一场有声音的对话。",
              detail: "选择音色并连接 Claude 后，你可以输入文字，或按住录音按钮说话。")
          } else {
            ForEach(store.conversation) { line in
              HStack(alignment: .top) {
                if line.user { Spacer(minLength: 80) }
                VStack(alignment: .leading, spacing: 9) {
                  Text(line.user ? "你" : "VoiceDock").font(.system(size: 10, weight: .medium))
                    .foregroundStyle(.secondary)
                  Text(line.text).font(.system(size: 14)).lineSpacing(5).textSelection(.enabled)
                }.padding(17).background(
                  line.user ? Color.dockAccent.opacity(0.07) : .primary.opacity(0.035),
                  in: RoundedRectangle(cornerRadius: 12))
                if !line.user { Spacer(minLength: 80) }
              }
            }
          }
          Divider()
          HStack(spacing: 12) {
            TextField("说点什么…", text: $text).textFieldStyle(.roundedBorder).onSubmit {
              let value = text
              text = ""
              Task { await store.sendConversation(value) }
            }
            Button("发送", systemImage: "arrow.up") {
              let value = text
              text = ""
              Task { await store.sendConversation(value) }
            }.disabled(!store.conversing || text.isEmpty)
          }
          HStack {
            Button(
              store.recording ? "结束录音" : "录音说话",
              systemImage: store.recording ? "stop.fill" : "mic.fill"
            ) {
              if store.recording {
                store.endDictation()
              } else {
                store.interruptConversation()
                Task { await store.beginDictation(insert: false, forConversation: true) }
              }
            }.disabled(!store.conversing)
            if store.recording { WaveBars(level: store.rms) }
            Spacer()
            Button("打断回应", systemImage: "hand.raised") { store.interruptConversation() }.disabled(
              !store.conversing)
          }
        }.frame(minHeight: 350)
      }
    }
  }
}

struct DashboardView: View {
  @EnvironmentObject var store: AppState
  var values: [Double] { store.metrics.compactMap(\.response_ms).sorted() }
  func percentile(_ fraction: Double) -> String {
    values.isEmpty
      ? "—"
      : String(
        format: "%.0f", values[min(values.count - 1, Int(Double(values.count - 1) * fraction))])
  }
  var body: some View {
    VStack(spacing: 22) {
      Panel {
        HStack {
          MetricTile(label: "说完到首包 · 中位数", value: percentile(0.5), suffix: "ms")
          Divider().frame(height: 45)
          MetricTile(label: "P90", value: percentile(0.9), suffix: "ms")
          Divider().frame(height: 45)
          MetricTile(label: "已记录对话", value: "\(store.metrics.count)", suffix: "轮")
        }
      }
      Panel {
        VStack(alignment: .leading, spacing: 20) {
          SectionLabel(title: "每一轮的等待", detail: "来自真实对话的单调时钟记录")
          if store.metrics.isEmpty {
            EmptyState(
              icon: "chart.bar.xaxis", title: "先聊一会儿，再看看速度。",
              detail: "每轮对话会记录 Claude 首 token、第一句切分与 TTS 首包时间。目标线为 1.8 秒。")
          } else {
            Chart {
              ForEach(Array(store.metrics.prefix(20).reversed().enumerated()), id: \.element.id) {
                index, m in
                BarMark(x: .value("轮次", index + 1), y: .value("延迟", m.response_ms ?? 0))
                  .foregroundStyle(Color.dockAccent)
              }
              RuleMark(y: .value("目标", 1800)).lineStyle(StrokeStyle(dash: [4, 4])).foregroundStyle(
                .orange
              ).annotation(position: .top, alignment: .trailing) {
                Text("1.8 秒目标").font(.system(size: 10))
              }
            }.frame(height: 240).chartYAxisLabel("毫秒")
          }
        }
      }
      Panel {
        VStack(alignment: .leading, spacing: 18) {
          SectionLabel(title: "延迟分布")
          if values.isEmpty {
            Text("暂无实测数据").font(.system(size: 12)).foregroundStyle(.secondary).padding(
              .vertical, 30)
          } else {
            Chart {
              ForEach(Array(values.enumerated()), id: \.offset) { _, value in
                BarMark(x: .value("毫秒", value), y: .value("数量", 1)).foregroundStyle(
                  Color.dockAccent.opacity(0.7))
              }
            }.frame(height: 170)
          }
        }
      }
      HStack {
        Spacer()
        Button("导出原始 JSONL", systemImage: "square.and.arrow.up") {
          Task {
            await store.perform {
              let request = try store.engine.request("/v1/metrics/export")
              let (data, _) = try await URLSession.shared.data(for: request)
              let panel = NSSavePanel()
              panel.nameFieldStringValue = "voicedock-metrics.jsonl"
              if panel.runModal() == .OK, let url = panel.url { try data.write(to: url) }
            }
          }
        }.disabled(store.metrics.isEmpty)
      }
    }
  }
}

private func localTimestamp(_ text: String) -> String {
  let parser = ISO8601DateFormatter()
  parser.formatOptions = [.withInternetDateTime, .withFractionalSeconds]
  guard let date = parser.date(from: text) else { return text }
  let formatter = DateFormatter()
  formatter.locale = Locale(identifier: "zh_CN")
  formatter.timeZone = .current
  formatter.dateFormat = "MM-dd HH:mm"
  return formatter.string(from: date)
}
