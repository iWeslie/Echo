import Charts
import SwiftUI

struct TrainingView: View {
  @EnvironmentObject var store: AppState
  @Environment(\.dismiss) private var dismiss
  let projectID: String
  @AppStorage("sshHost") private var host = ""
  @AppStorage("sshUser") private var user = ""
  @State private var dataset = ""
  @State private var remote = "/tmp/voicedock"
  @State private var epochs = 10
  @State private var batch = 4
  @State private var ack = false
  @State private var job: Job?
  @State private var busy = false
  var body: some View {
    VStack(alignment: .leading, spacing: 20) {
      HStack {
        Text("远程深度微调").font(.system(size: 24, weight: .semibold))
        Spacer()
        Button("关闭") { dismiss() }
      }
      Text("实验性 SFT 编排。需要自行配置的 NVIDIA CUDA 主机；检查点往返转换尚待真机验收。训练完成后保留 L1 默认音色，等待质量评估。").font(
        .system(size: 12)
      ).foregroundStyle(.secondary).lineSpacing(4)
      Form {
        HStack {
          TextField("SSH 主机", text: $host)
          TextField("用户名", text: $user)
        }
        TextField("远程工作目录", text: $remote)
        HStack {
          TextField("已导出的数据集目录", text: $dataset)
          Button("选择…") { dataset = store.pickFile(directories: true)?.path ?? dataset }
        }
        Stepper("训练轮数：\(epochs)", value: $epochs, in: 1...100)
        Stepper("批大小：\(batch)", value: $batch, in: 1...32)
        Toggle("将所选数据集上传到上述 SSH 主机", isOn: $ack)
      }.formStyle(.grouped)
      if let job {
        ProgressView(value: job.progress)
        Text(job.message).font(.system(size: 11)).textSelection(.enabled)
        if let loss = job.loss, !loss.isEmpty {
          Chart(Array(loss.enumerated()), id: \.offset) { _, point in
            LineMark(x: .value("步", point.step), y: .value("损失", point.value)).foregroundStyle(
              Color.dockAccent)
          }.frame(height: 120)
        }
        if let log = job.log {
          ScrollView {
            Text(log.suffix(15).joined(separator: "\n")).font(.system(size: 9, design: .monospaced))
              .textSelection(.enabled).frame(maxWidth: .infinity, alignment: .leading)
          }.frame(height: 100)
        }
      }
      HStack {
        if busy { ProgressView().controlSize(.small) }
        Spacer()
        Button("开始远程训练") {
          busy = true
          Task {
            await store.perform {
              let initial: Job = try await store.engine.call(
                "/v1/training/jobs", method: "POST",
                body: [
                  "project_id": projectID, "host": host, "user": user, "dataset_path": dataset,
                  "remote_dir": remote, "epochs": epochs, "batch_size": batch, "upload_ack": ack,
                ])
              try await store.engine.awaitJob(initial) { job = $0 }
            }
            busy = false
          }
        }.buttonStyle(.borderedProminent).disabled(
          busy || !ack || dataset.isEmpty || host.isEmpty || user.isEmpty)
      }
    }.padding(30).frame(width: 660)
  }
}

struct ABComparisonView: View {
  @EnvironmentObject var store: AppState
  @Environment(\.dismiss) private var dismiss
  let text: String
  @State private var first = ""
  @State private var second = ""
  @State private var swapped = Bool.random()
  @State private var voted = false
  var body: some View {
    VStack(alignment: .leading, spacing: 23) {
      HStack {
        Text("盲听 A / B").font(.system(size: 24, weight: .semibold))
        Spacer()
        Button("关闭") {
          store.cancelSpeech()
          dismiss()
        }
      }
      HStack {
        Picker("版本一", selection: $first) { ForEach(store.voices) { Text($0.name).tag($0.id) } }
        Picker("版本二", selection: $second) { ForEach(store.voices) { Text($0.name).tag($0.id) } }
      }
      Text("两个音色随机映射为 A 和 B，选择前不会揭示对应关系。").font(.system(size: 12)).foregroundStyle(.secondary)
      Text(text).font(.system(size: 15)).lineSpacing(6).frame(maxHeight: 100)
      HStack(spacing: 25) {
        ForEach(["A", "B"], id: \.self) { label in
          VStack(spacing: 14) {
            Button("播放 \(label)", systemImage: "play.fill") {
              store.cancelSpeech()
              store.selectedVoice = voice(label)
              Task { await store.synthesize(text) }
            }.buttonStyle(.borderedProminent)
            Button("更喜欢 \(label)") {
              var records =
                UserDefaults.standard.array(forKey: "abPreferences") as? [[String: String]] ?? []
              records.append([
                "preferred": voice(label), "other": voice(label == "A" ? "B" : "A"),
                "date": ISO8601DateFormatter().string(from: Date()),
              ])
              UserDefaults.standard.set(records, forKey: "abPreferences")
              voted = true
            }.disabled(voted || first == second)
          }
        }
      }.frame(maxWidth: .infinity)
      if voted {
        Text(
          "A：\(store.voices.first{$0.id==voice("A")}?.name ?? "")  ·  B：\(store.voices.first{$0.id==voice("B")}?.name ?? "")"
        ).font(.system(size: 12)).foregroundStyle(Color.dockAccent)
      }
    }.padding(30).frame(width: 620).onAppear {
      first = store.voices.first?.id ?? ""
      second = store.voices.dropFirst().first?.id ?? first
    }
  }
  func voice(_ label: String) -> String { (label == "A") != swapped ? first : second }
}
