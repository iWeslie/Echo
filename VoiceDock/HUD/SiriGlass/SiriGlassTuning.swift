// SiriGlass 光效的可调参数：模糊衰减曲线（离光效轮廓越远、模糊越弱的非线性渐变）、
// 过渡带长度、最大模糊半径、辉光半径与强度。
//
// 提交后的参数保存在共享偏好域 com.weslie.voicedock.siriglass 里，开发版与安装版读同一份，
// 并通过分布式通知让正在运行的每一个 VoiceDock 立即换上新参数（「全局生效」）。
import Foundation

struct SiriGlassTuning: Codable, Equatable, Sendable {
    /// 曲线控制点：x = 离轮廓的距离（0…1，对应 0…band pt），y = 模糊强度（0…1，对应 0…maxRadius）
    struct Point: Codable, Equatable, Sendable {
        var x: Double
        var y: Double
    }

    var points: [Point]
    /// 长尾过渡带长度（pt）：曲线横轴的终点
    var band: Double
    /// 最大模糊半径（pt）：曲线纵轴 1.0 对应的半径
    var maxRadius: Double
    /// 紧贴轮廓的辉光衰减半径（pt）
    var glowRadius: Double
    /// 辉光强度倍数
    var glowStrength: Double

    /// 原版参数。曲线是对原公式
    /// `0.65·exp(-d/2.5) + 0.35·(1 - d/36)^1.6` 的 7 点单调三次插值，全程误差 < 2.5/255。
    static let factory = SiriGlassTuning(
        points: [0, 1.2, 3, 6, 12, 22, 36].map { d in Point(x: d / 36, y: originalFalloff(d)) },
        band: 36, maxRadius: 3, glowRadius: 4, glowStrength: 1)

    static func originalFalloff(_ distance: Double) -> Double {
        let t = min(distance / 36, 1)
        return 0.65 * exp(-distance / 2.5) + 0.35 * pow(1 - t, 1.6)
    }

    /// 取值范围，编辑器的滑块和读取外部数据时的校验共用
    static let bandRange: ClosedRange<Double> = 6...120
    static let maxRadiusRange: ClosedRange<Double> = 0.5...16
    static let glowRadiusRange: ClosedRange<Double> = 1...16
    static let glowStrengthRange: ClosedRange<Double> = 0...2.5

    /// 规整：控制点按 x 排序、限定在 0…1，首尾点固定在 x = 0 / 1，参数夹到合法范围
    func normalized() -> SiriGlassTuning {
        var copy = self
        var pts = points
            .filter { $0.x.isFinite && $0.y.isFinite }
            .map { Point(x: min(max($0.x, 0), 1), y: min(max($0.y, 0), 1)) }
            .sorted { $0.x < $1.x }
        if pts.count < 2 { pts = Self.factory.points }
        pts[0].x = 0
        pts[pts.count - 1].x = 1
        copy.points = pts
        copy.band = Self.clamp(band, Self.bandRange)
        copy.maxRadius = Self.clamp(maxRadius, Self.maxRadiusRange)
        copy.glowRadius = Self.clamp(glowRadius, Self.glowRadiusRange)
        copy.glowStrength = Self.clamp(glowStrength, Self.glowStrengthRange)
        return copy
    }

    private static func clamp(_ v: Double, _ r: ClosedRange<Double>) -> Double {
        v.isFinite ? min(max(v, r.lowerBound), r.upperBound) : r.lowerBound
    }

    /// 单调三次 Hermite 插值（Fritsch–Carlson）：像修图软件里的曲线一样平滑地穿过每个点，
    /// 但在两点之间不会冲过头（不会出现比两端都强或都弱的「鼓包」）。
    func curve() -> MonotoneCurve { MonotoneCurve(points: points) }

    /// 把曲线按距离采样成查找表（index / samplesPerUnit = 归一化距离 0…1）
    func lookupTable(samples: Int) -> [Float] {
        let c = curve()
        return (0...samples).map { i in Float(min(max(c.value(at: Double(i) / Double(samples)), 0), 1)) }
    }
}

struct MonotoneCurve: Sendable {
    private let xs: [Double]
    private let ys: [Double]
    private let ms: [Double]

    init(points: [SiriGlassTuning.Point]) {
        // 相同 x 的点只保留最后一个，避免除零
        var px: [Double] = [], py: [Double] = []
        for p in points.sorted(by: { $0.x < $1.x }) {
            if let last = px.last, abs(p.x - last) < 1e-6 { py[py.count - 1] = p.y } else { px.append(p.x); py.append(p.y) }
        }
        if px.count < 2 { px = [0, 1]; py = [py.first ?? 1, py.first ?? 0] }
        let n = px.count
        var d = [Double](repeating: 0, count: n - 1)
        for i in 0..<(n - 1) { d[i] = (py[i + 1] - py[i]) / (px[i + 1] - px[i]) }
        var m = [Double](repeating: 0, count: n)
        m[0] = d[0]; m[n - 1] = d[n - 2]
        for i in 1..<(n - 1) { m[i] = d[i - 1] * d[i] <= 0 ? 0 : (d[i - 1] + d[i]) / 2 }
        for i in 0..<(n - 1) {
            if d[i] == 0 { m[i] = 0; m[i + 1] = 0; continue }
            let a = m[i] / d[i], b = m[i + 1] / d[i], s = a * a + b * b
            if s > 9 { let t = 3 / s.squareRoot(); m[i] = t * a * d[i]; m[i + 1] = t * b * d[i] }
        }
        xs = px; ys = py; ms = m
    }

    func value(at x: Double) -> Double {
        if x <= xs[0] { return ys[0] }
        if x >= xs[xs.count - 1] { return ys[ys.count - 1] }
        var lo = 0, hi = xs.count - 1
        while hi - lo > 1 { let mid = (lo + hi) / 2; if xs[mid] <= x { lo = mid } else { hi = mid } }
        let h = xs[hi] - xs[lo], t = (x - xs[lo]) / h
        let t2 = t * t, t3 = t2 * t
        return (2 * t3 - 3 * t2 + 1) * ys[lo] + (t3 - 2 * t2 + t) * h * ms[lo]
            + (-2 * t3 + 3 * t2) * ys[hi] + (t3 - t2) * h * ms[hi]
    }
}

/// 已提交的全局参数。任何线程可读；写入只发生在主线程的「提交」。
final class SiriGlassTuningStore: @unchecked Sendable {
    static let shared = SiriGlassTuningStore()
    static let suiteName = "com.weslie.voicedock.siriglass"
    static let didChange = Notification.Name("SiriGlassTuningDidChange")
    private static let distributedName = Notification.Name("com.weslie.voicedock.siriglass.tuningChanged")
    private static let key = "tuning"

    private let lock = NSLock()
    private var value: SiriGlassTuning
    private let defaults = UserDefaults(suiteName: SiriGlassTuningStore.suiteName)
    private var observer: NSObjectProtocol?

    private init() {
        value = .factory
        // 单元测试只验证原版光效，不读这台电脑上提交过的参数
        guard NSClassFromString("XCTestCase") == nil else { return }
        value = Self.load(from: defaults) ?? .factory
        observer = DistributedNotificationCenter.default().addObserver(
            forName: Self.distributedName, object: nil, queue: .main
        ) { [weak self] _ in self?.reloadFromDisk() }
    }

    var committed: SiriGlassTuning {
        lock.lock(); defer { lock.unlock() }; return value
    }

    /// 保存为全局参数，并通知本进程与其他 VoiceDock 进程
    func commit(_ tuning: SiriGlassTuning) {
        let clean = tuning.normalized()
        lock.lock(); value = clean; lock.unlock()
        guard NSClassFromString("XCTestCase") == nil else { return }
        if let data = try? JSONEncoder().encode(clean) { defaults?.set(data, forKey: Self.key) }
        NotificationCenter.default.post(name: Self.didChange, object: nil)
        DistributedNotificationCenter.default().postNotificationName(
            Self.distributedName, object: nil, userInfo: nil, deliverImmediately: true)
    }

    private func reloadFromDisk() {
        // 另一个进程刚写入：先让本进程的偏好缓存与磁盘同步
        CFPreferencesAppSynchronize(Self.suiteName as CFString)
        guard let loaded = Self.load(from: defaults) else { return }
        lock.lock()
        let changed = loaded != value
        value = loaded
        lock.unlock()
        if changed { NotificationCenter.default.post(name: Self.didChange, object: nil) }
    }

    private static func load(from defaults: UserDefaults?) -> SiriGlassTuning? {
        guard let data = defaults?.data(forKey: key),
              let decoded = try? JSONDecoder().decode(SiriGlassTuning.self, from: data) else { return nil }
        return decoded.normalized()
    }
}
