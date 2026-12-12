"""Shared SVG renderer. Run directly to rebuild the live dictation comparisons."""
import csv
from math import isfinite
from pathlib import Path
from statistics import median
from xml.sax.saxutils import escape

HERE = Path(__file__).resolve().parent
INK, GRAY, LINE = "#172338", "#475972", "#dae4f1"
BLUE, PURPLE = "#125fce", "#5a43c2"


class Figure:
    def __init__(self, title, description, height):
        self.svg = [
            f'<svg xmlns="http://www.w3.org/2000/svg" width="1280" height="{height}" viewBox="0 0 1280 {height}" role="img">',
            f'<title>{escape(title)}</title><desc>{escape(description)}</desc>',
            '<g font-family="-apple-system, BlinkMacSystemFont, Inter, system-ui, sans-serif">',
        ]

    def save(self, name, zh):
        filename = name + (".zh-CN" if zh else "") + ".svg"
        (HERE / filename).write_text("\n".join(self.svg) + "\n</g></svg>\n", encoding="utf-8")

    def text(self, x, y, value, size=25, color=INK, weight=450, anchor="start"):
        self.svg.append(f'<text x="{x}" y="{y}" text-anchor="{anchor}" font-size="{size}" '
                   f'font-weight="{weight}" fill="{color}">{escape(value)}</text>')

    def box(self, x, y, w, h, r, color, outline="none"):
        self.svg.append(f'<rect x="{x}" y="{y}" width="{w:.2f}" height="{h}" rx="{r}" '
                   f'fill="{color}" stroke="{outline}" stroke-width="2"/>')

    def right(self, x, y, value, color=INK, size=25, weight=500):
        self.text(x, y, value, size, color, weight, "end")

    def divider(self, y):
        self.svg.append(f'<path d="M44 {y}h1192" stroke="{LINE}" stroke-width="2"/>')


def chart(rows, *, chinese_audio, zh):
    """rows contains (model, median_ms, p95_ms, normalized_WER_percent or None, total_s)."""
    def lang(en, cn):
        return cn if zh else en

    key = "mandarin" if chinese_audio else "english"
    title = lang("Echo  /  Chinese models", "Echo  /  中文模型测试") if chinese_audio else lang(
        "Echo  /  English models", "Echo  /  英文模型测试")
    description = lang("Warm model times for complete clips.", "模型预热后的整段转写耗时。")
    local_bottom = 211 + 65 * len(rows)
    fig = Figure(title, description, local_bottom)
    text, right, box = fig.text, fig.right, fig.box
    # The local bars start at zero and encode median full-clip time only.
    box(1, 1, 1278, local_bottom - 2, 30, "#ffffff", LINE)
    text(44, 60, title, 36, INK, 680)
    right(1236, 58, lang("ON DEVICE", "本机模型实测"), BLUE, 22, 650)
    count = lang("167 clips  ·  2.92 s average", "167 段录音，平均 2.92 秒") if chinese_audio else lang(
        "73 clips  ·  6.59 s average", "73 段录音，平均 6.59 秒")
    text(44, 105, count + lang("  ·  Warm models  ·  Full clips, excluding capture and insertion",
                              "  ·  模型已预热  ·  整段转写，不含收音与写入"), 23, GRAY)
    fig.divider(132)
    text(44, 175, lang("Model", "本地模型"), 22, GRAY)
    p50_x, p95_x, total_x = (862, 1062, 1236) if chinese_audio else (824, 982, 1120)
    width = 344 if chinese_audio else 302
    text(364, 175, lang("Time per clip", "每段转写耗时"), 22, GRAY)
    right(p50_x, 175, lang("Median", "中位数"), GRAY, 22)
    right(p95_x, 175, "P95", GRAY, 22)
    right(total_x, 175, lang("Total", "累计"), GRAY, 22)
    if not chinese_audio:
        right(1236, 175, lang("WER", "词错率"), GRAY, 22)
    scale = width / max(row[1] for row in rows)
    for i, (name, p50, p95, wer, total) in enumerate(rows):
        y = 234 + 65*i
        text(44, y, name, 24, INK, 560)
        box(364, y-18, width, 17, 8.5, "#e8eff9")
        box(364, y-18, scale * p50, 17, 8.5, "#2777eb")
        decimals = 1 if chinese_audio else 0
        right(p50_x, y, f"{p50:,.{decimals}f} ms", BLUE, 24, 630)
        right(p95_x, y, f"{p95:,.{decimals}f} ms", INK, 24)
        right(total_x, y, f"{total:.1f} s", INK, 24)
        if wer is not None:
            right(1236, y, f"{wer:.2f}%", INK, 24)

    fig.save(key, zh)


def live_chart(zh):
    """App timings are from SGLang Omni, Dec 9, 2026. See MacApps.md for sources."""
    def t(en, cn):
        return cn if zh else en

    with (HERE / "streaming.csv").open(encoding="utf-8") as file:
        trials = list(csv.DictReader(file))
    first = [float(row["first_partial_ms"]) for row in trials]
    final = [float(row["stop_to_final_ms"]) for row in trials]
    if len(trials) != 7 or not all(isfinite(v) and v > 0 for v in first + final):
        raise ValueError("Expected the seven real-time replay measurements")
    live = sum(int(row["partials_before_stop"]) > 0 for row in trials)

    local = t("On device", "本机")
    cloud = t("Cloud", "云端")
    revision = t("Qwen3-4B revision", "Qwen3-4B 润色")
    # Times are release to last editor write, in seconds. None means no matched trial.
    # https://www.sglang.io/blog/voxt-dictation
    rows = [
        ("Echo", local, t("Live text · Queued Return", "边说边出字 · 回车暂存"), None),
        (t("WeChat Input", "微信输入法"), cloud, t("Live text on Mac", "Mac 实时语音输入"), None),
        (t("Doubao IME", "豆包输入法"), t("Cloud or pack¹", "云端或离线包¹"), t("Live text · Dialects", "实时输入 · 方言识别"), None),
        ("Typeless", cloud, t("Contextual transcription", "结合上下文识别"), (2.36, 5.15)),
        ("Wispr Flow", cloud, t("Cloud dictation", "云端听写"), (0.69, 1.08)),
        ("Voxt", local, t("Recognition only", "仅识别"), (0.13, 0.21)),
        ("Voxt", local, revision, (0.79, 1.52)),
        ("VoiceInk", local, revision, (1.98, 2.92)),
        ("Aqua Voice", cloud, t("Realtime Mode", "实时模式"), None),
        (t("Apple Dictation", "Apple 听写"), t("Varies¹", "视设备和语言¹"), t("Built into macOS", "macOS 内置"), None),
        ("Superwhisper", local, t("Local model selected", "选择本地模型"), None),
        ("FluidVoice", local, t("Local model selected", "选择本地模型"), None),
        (t("Qwen IME", "千问输入法"), cloud, t("Dictation and revision", "语音输入与润色"), None),
        (t("Sogou IME", "搜狗输入法"), t("Unverified", "未核实"), t("Mac voice input", "Mac 语音输入"), None),
    ]
    title = t("Live dictation on Mac", "Mac 实时听写对比")
    desc = t("Echo streaming engine measurements and separate Mac app insertion results.",
             "Echo 流式引擎数据和 Mac 应用最终写入时间的计时范围不同。")
    footer = 396 + 54 * len(rows)
    height = footer + 145
    fig = Figure(title, desc, height)
    text, right, box = fig.text, fig.right, fig.box
    fig.svg.append('<defs><linearGradient id="tint" x2="1" y2="0.5">'
                   '<stop stop-color="#e6f4ff"/><stop offset="0.52" stop-color="#f0f1ff"/>'
                   '<stop offset="1" stop-color="#fff0f8"/></linearGradient></defs>')
    box(1, 1, 1278, height-2, 30, "#ffffff", LINE)
    box(18, 18, 1244, 271, 22, "url(#tint)")
    text(47, 76, "Echo", 43, INK, 730)
    text(188, 74, t("Speak offline. Let go and press Return.", "离线听写，松手就能按回车。"), 34, BLUE, 650)
    metrics = [
        (48, f"{live} / {len(trials)}", t("Text returned before stop", "停止前已返回文字")),
        (426, f"{median(first):.0f} ms", t("First partial · median", "首次返回文字中位数")),
        (844, f"{median(final):.0f} ms", t("Stop to final · median", "停止至最终结果中位数")),
    ]
    for x, value, caption in metrics:
        text(x, 158, value, 47, INK, 670)
        text(x, 201, caption, 25, GRAY, 500)
    text(48, 257, t("Echo engine only  ·  7 real-time synthetic replays  ·  Excludes Mac key events and editor writes",
                    "仅测 Echo 引擎  ·  7 组实时回放的合成语音  ·  不含物理按键和编辑器写入"), 23, GRAY)

    text(44, 342, title, 32, INK, 650)
    right(1236, 340, t("Key release to final write", "松键至最后一次写入"), PURPLE, 26, 630)
    for x, label in [(44, t("App", "应用")), (269, t("Recognition", "识别位置")), (505, t("Mode or feature", "模式或功能"))]:
        text(x, 388, label, 22, GRAY, 530)
    right(1094, 388, t("Median", "中位数"), GRAY, 22)
    right(1236, 388, "P95", GRAY, 22)
    max_p50 = max(pair[0] for *_, pair in rows if pair)
    for index, (app, where, mode, times) in enumerate(rows):
        y = 437 + 54 * index
        if index == 0:
            box(22, y-35, 1236, 52, 12, "#e8f3ff")
        elif index % 2 == 0:
            box(22, y-35, 1236, 52, 9, "#f7f9fc")
        text(44, y, app, 25, BLUE if not index else INK, 680 if not index else 580)
        text(269, y, where, 23, "#007569" if where == local else GRAY, 560)
        text(505, y, mode, 23, BLUE if not index else INK, 550 if not index else 430)
        if times is not None:
            p50, p95 = times
            box(810, y-16, 160, 13, 6, "#e9e6f7")
            box(810, y-16, 160*p50/max_p50, 13, 6, "#7860dc")
            right(1094, y, f"{p50:.2f} s", PURPLE, 24, 620)
            right(1236, y, f"{p95:.2f} s", INK, 24)
        else:
            right(1094, y, "—", GRAY)
            right(1236, y, "—", GRAY)
    fig.divider(footer+15)
    for i, line in enumerate([
        t("Purple bars show median time in the Voxt team’s 150-utterance Mac test (Dec 2026).",
          "紫色条形表示 Voxt 团队 2026 年 12 月 Mac 测试的上屏中位数，合并统计 150 段中英文语音。"),
        t("Dashes mark apps outside that test. Echo’s engine times exclude typing into the app.",
          "横线表示该项未参加这组测试。Echo 的引擎耗时与其他应用的最终写入时间不可直接排名。"),
        t("¹ Check Mac settings for Apple and offline pack availability for Doubao. Local models need setup.",
          "¹ Apple 听写视系统设置而定。豆包离线包以所用版本为准。本地模型需要先下载。"),
    ]):
        text(44, footer+53+34*i, line, 22, GRAY)
    fig.save("live", zh)


if __name__ == "__main__":
    for language in (False, True):
        live_chart(language)
