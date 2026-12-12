"""Shared SVG renderer. Run directly to rebuild the live dictation comparisons."""
import csv
from math import ceil, isfinite, sqrt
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


def textedit_timings():
    """Summarize the release-only runs and check the paired Return runs separately."""
    expected = {f"{lang}{n:02}" for lang in ("zh", "en") for n in range(1, 21)}
    groups = {0: {}, 1: {}}
    with (HERE / "textedit.csv").open(encoding="utf-8") as file:
        for row in csv.DictReader(file):
            key, enter = row["case"], int(row["immediate_return"])
            checks = (row["document_match"], row["initial_capital_only"])
            if key in groups[enter] or checks not in (("1", "0"), ("0", "1"), ("0", "0")):
                raise ValueError(f"Invalid document check for {key}")
            if "1" in checks:
                signed, wait = float(row["signed_final_frame_ms"]), float(row["wait_ms"])
                if not isfinite(signed) or wait != max(0, signed) or int(row["line_breaks"]) != enter:
                    raise ValueError(f"Invalid frame timing or newline count for {key}")
            elif row["signed_final_frame_ms"] or row["wait_ms"]:
                raise ValueError(f"Incomplete text has no final frame for {key}")
            request, posted = row["return_requested_ms"], row["return_posted_ms"]
            if enter:
                if not 0 <= float(request) <= float(posted) or not isfinite(float(posted)):
                    raise ValueError(f"Invalid Return timing for {key}")
            elif request or posted:
                raise ValueError(f"Unexpected Return for {key}")
            groups[enter][key] = row
    if any(group.keys() != expected for group in groups.values()):
        raise ValueError("Expected 20 Mandarin and 20 English trials in each group")
    for key in expected:
        if groups[0][key]["pcm_ms"] != groups[1][key]["pcm_ms"]:
            raise ValueError(f"Audio duration differs for {key}")

    def summary(group):
        times = sorted(float(r["wait_ms"]) for r in group.values() if r["wait_ms"])
        if not times:
            raise ValueError("No complete transcripts to time")
        exact = sum(int(r["document_match"]) for r in group.values())
        return len(times), exact, median(times), times[ceil(0.95 * len(times)) - 1]

    return len(expected), summary(groups[0]), summary(groups[1])


def live_chart(zh, total, release, with_return):
    """Both rows time stable text. The Return row also requires one trailing newline."""
    complete, release_exact, p50_ms, p95_ms = release
    success, return_exact, return_median, return_p95 = with_return
    for count, exact, middle, high in (release, with_return):
        if not (0 <= exact <= count <= total and 0 <= middle <= high and isfinite(high)):
            raise ValueError("Invalid TextEdit counts or latency percentiles")

    def t(en, cn):
        return cn if zh else en

    # Median and P95 in seconds. See MacApps.md and https://www.sglang.io/blog/voxt-dictation.
    apps = [
        ("Voxt", t("Local · ASR only", "本机 · 仅识别"), 0.13, 0.21),
        ("Wispr Flow", t("Cloud", "云端"), 0.69, 1.08),
        ("Voxt", t("Local · Qwen3-4B", "本机 · Qwen3-4B"), 0.79, 1.52),
        ("VoiceInk", t("Local · Qwen3-4B", "本机 · Qwen3-4B"), 1.98, 2.92),
        ("Typeless", t("Cloud", "云端"), 2.36, 5.15),
    ]
    # Stop to final text in a second study. https://github.com/tornikegomareli/talkify-latency-bench
    short_phrase = [
        ("Talkify", "SpeechAnalyzer", 0.123, 0.140),
        ("Spokenly", "Parakeet V3", 0.189, 0.209),
        ("superwhisper", "Standard EN", 0.216, 0.247),
        ("VoiceInk", "Parakeet V3", 0.324, 0.351),
        ("Wispr Flow", t("Cloud", "云端"), 0.587, 0.693),
        ("Aqua Voice", t("Avalon · Cloud", "Avalon · 云端"), 0.630, 0.872),
        ("MacWhisper", "Large v3 Turbo", 1.149, 1.226),
    ]
    red, muted_red = "#cb203f", "#9d2944"
    heading = t("Mac dictation", "实时听写")
    metric = t("Stop to final text", "停止听写到文字稳定")
    desc = t(f"Echo in TextEdit. Release only, {complete}/{total} complete ({release_exact} exact), median {p50_ms:.0f} ms, P95 {p95_ms:.0f} ms. "
             f"With immediate Return, {success}/{total} complete ({return_exact} exact), median {return_median:.0f} ms, P95 {return_p95:.0f} ms.",
             f"Echo 在文本编辑中只松键，{complete}/{total} 句完整写入，其中 {release_exact} 句逐字一致。中位数 {p50_ms:.0f} 毫秒，P95 为 {p95_ms:.0f} 毫秒。"
             f"松手即按回车，{success}/{total} 句完整写入并换行，中位数 {return_median:.0f} 毫秒，P95 为 {return_p95:.0f} 毫秒。")
    mobile_height = 152 if zh else 0
    height = 1258 + mobile_height
    fig = Figure(heading + " · " + metric, desc, height)
    text, right, box = fig.text, fig.right, fig.box
    fig.svg.append('<defs><linearGradient id="tint" x2="1" y2="0.5">'
                   '<stop stop-color="#ffe4ea"/><stop offset="1" stop-color="#fff5f4"/>'
                   '</linearGradient></defs>')
    box(1, 1, 1278, height - 2, 30, "#ffffff", LINE)
    text(44, 64, heading, 39, INK, 700)
    right(1236, 62, metric, GRAY, 29, 560)
    fig.divider(91)

    # A shared square-root axis gives subsecond results room while retaining zero.
    # Only the endpoints encode values. Segment lengths are nonlinear.
    start, width = 487, 417
    ticks = (0, 0.1, 0.5, 1, 2, 4, 6)

    def position(seconds):
        if not 0 <= seconds <= ticks[-1]:
            raise ValueError(f"Outside the chart scale: {seconds} s")
        return start + width * sqrt(seconds / ticks[-1])

    def dot(x, y, radius, color):
        fig.svg.append(f'<circle cx="{x:.2f}" cy="{y}" r="{radius}" fill="{color}"/>')

    def track(y, p50, p95, echo=False):
        x1, x2 = position(p50), position(p95)
        color = red if echo else PURPLE
        faint = "#f4c6ce" if echo else "#e4e0f6"
        box(start, y - 2, width, 4, 2, faint)
        for tick in ticks[1:-1]:
            box(position(tick) - 1, y - 5, 2, 10, 1, faint)
        box(x1, y - 4, x2 - x1, 8, 4, "#f76b82" if echo else "#9983e9")
        dot(x1, y, 9 if echo else 7, color)
        # Outline the tick to preserve it when both values are close.
        box(x2 - 3.5, y - 14, 7, 28, 3, "#ffffff")
        box(x2 - 2, y - 13, 4, 26, 2, color)

    text(44, 139, t("App", "应用"), 23, GRAY)
    text(256, 139, t("Mode", "模式"), 23, GRAY)
    for sec in ticks:
        text(position(sec), 139, f"{sec}s", 20, GRAY, 480, "middle")
    dot(969 if zh else 957, 130, 7, INK)
    right(1059, 139, t("Median", "中位数"), INK, 25, 600)
    box(1168, 118, 4, 24, 2, INK)
    right(1236, 139, "P95", INK, 25, 600)

    box(18, 163, 1244, 228, 20, "url(#tint)")
    text(44, 218, "Echo", 43, red, 740)
    text(44, 276, t("Local · M4", "本机识别 · M4"), 24, muted_red, 600)
    for y, mode, data in (
        (205, t("Release only", "只松开地球键"), release),
        (266, t("Instant Return", "松手即按回车"), with_return),
    ):
        _, _, middle, high = data
        text(256, y + 9, mode, 26, muted_red, 620)
        track(y, middle / 1000, high / 1000, echo=True)
        for x, ms in [(1059, middle), (1236, high)]:
            right(x, y + 12, f"{ms:.0f} ms", red, 35, 720)
    box(44, 301, 1192, 2, 1, "#f5ccd3")
    text(44, 340, f"{success} / {total}", 32, red, 720)
    text(256, 337, t("Complete with one line break", "立即回车后，完整写入并换行一次"), 24, muted_red, 640)
    right(1236, 337, t(f"{return_exact} exact  ·  {success - return_exact} auto-capitalized",
                       f"{return_exact} 句逐字一致  ·  {success - return_exact} 句仅首字母变为大写"), muted_red, 23, 540)
    text(44, 374, t(f"Simulated Globe release to stable text in TextEdit  ·  {complete}/{total} complete without Return",
                    f"模拟松开地球键到「文本编辑」窗口文字稳定  ·  每组各 20 句普通话和英文  ·  只松键时 {complete}/{total} 句完整"),
         22, muted_red, 500)

    # Founder Park, first published Nov 27, 2025. One mobile example per input method.
    # https://hub.baai.ac.cn/view/50742
    if zh:
        teal = "#006c68"
        box(18, 411, 1244, 132, 20, "#eff9f8")
        text(44, 466, "手机听写 · 单次样例", 27, teal, 650)
        text(390, 466, "微信输入法", 26, INK, 610)
        text(544, 466, "1.08 秒", 30, teal, 670)
        text(734, 466, "豆包输入法", 26, INK, 610)
        text(888, 466, "2.05 秒", 30, teal, 670)
        text(44, 512, "Founder Park 团队测试  ·  语音结束到文字稳定  ·  每款各一例，无中位数和 P95  ·  2025 年 11 月", 23, GRAY)

    def study(top, title, caption, rows):
        text(44, top, title, 28, PURPLE, 650)
        right(1236, top, caption, GRAY, 23)
        for i, (name, mode, p50, p95) in enumerate(rows):
            y = top + 52 + 52 * i
            if not i % 2:
                box(20, y - 25, 1240, 50, 10, "#f7f6fc")
            text(44, y + 9, name, 25, INK, 600)
            text(256, y + 9, mode, 23, GRAY)
            track(y, p50, p95)
            right(1059, y + 9, f"{p50*1000:,.0f} ms", PURPLE, 26, 650)
            right(1236, y + 9, f"{p95*1000:,.0f} ms", INK, 25, 540)

    study(448 + mobile_height, t("Voxt study", "Voxt 团队测试"),
          t("Key release to final edit  ·  83 Mandarin + 67 English  ·  Dec 2026",
            "松键到最后一次写入  ·  普通话 83 段、英文 67 段  ·  2026 年 12 月"), apps)
    study(796 + mobile_height, t("Talkify study", "Talkify 团队测试"),
          t("Stop to final text  ·  One English phrase × 20  ·  M4 Max  ·  Aug 2026",
            "停止到文字稳定  ·  同一句英文重复 20 次  ·  M4 Max  ·  2026 年 8 月"), short_phrase)
    text(44, 1221 + mobile_height, t("Square-root time scale  ·  Audio and equipment differ. Compare results within each study.",
                     "时间轴使用平方根刻度，放大一秒内的差异。不同组的语音、硬件和输入方式不同，请在组内比较。"), 23, GRAY)
    fig.save("live", zh)


if __name__ == "__main__":
    timings = textedit_timings()
    for language in (False, True):
        live_chart(language, *timings)
