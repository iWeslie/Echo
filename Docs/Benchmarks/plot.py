"""Draw two separate timing studies. No network, fonts or plotting packages required."""
from pathlib import Path
from xml.sax.saxutils import escape

# SGLang Omni, 2026-12-09, end-to-end evaluation. Median and p95 in seconds.
# https://www.sglang.io/blog/voxt-dictation
# These are the published times, not measurements taken with Echo.
APPS = [
    ("Voxt", "ASR only", "仅识别", 0.13, 0.21),
    ("Wispr Flow", "Cloud", "云端", 0.69, 1.08),
    ("Voxt", "Local Qwen3-4B", "本地 Qwen3-4B", 0.79, 1.52),
    ("VoiceInk", "Local Qwen3-4B", "本地 Qwen3-4B", 1.98, 2.92),
    ("Typeless", "Cloud", "云端", 2.36, 5.15),
]
INK, GRAY, LINE = "#172338", "#475972", "#dae4f1"
BLUE, PURPLE = "#1464d9", "#6040c6"


def chart(rows, *, chinese_audio, zh):
    """rows contains (model, median_ms, p95_ms, normalized_WER_percent or None, total_s)."""
    def lang(en, cn):
        return cn if zh else en

    key = "mandarin" if chinese_audio else "english"
    title = lang("Echo  /  Chinese speech", "Echo  /  中文听写") if chinese_audio else lang(
        "Echo  /  English speech", "Echo  /  英文听写")
    description = lang("Local model times and a separate study of Mac dictation apps.",
                       "本地模型转写耗时与另一项Mac 应用上屏测试。")
    local_bottom = 211 + 65 * len(rows)
    apps_top = local_bottom + 20
    apps_bottom = apps_top + 543
    height = apps_bottom + (228 if chinese_audio else 0)
    svg = [
        f'<svg xmlns="http://www.w3.org/2000/svg" width="1280" height="{height}" viewBox="0 0 1280 {height}" role="img">',
        f'<title>{title}</title><desc>{description}</desc>',
        '<g font-family="-apple-system, BlinkMacSystemFont, Inter, system-ui, sans-serif">',
    ]

    def text(x, y, value, size=25, color=INK, weight=450, anchor="start"):
        svg.append(f'<text x="{x}" y="{y}" text-anchor="{anchor}" font-size="{size}" '
                   f'font-weight="{weight}" fill="{color}">{escape(value)}</text>')

    def box(x, y, w, h, r, color, outline="none"):
        svg.append(f'<rect x="{x}" y="{y}" width="{w:.2f}" height="{h}" rx="{r}" '
                   f'fill="{color}" stroke="{outline}" stroke-width="2"/>')

    def right(x, y, value, color=INK, size=25, weight=500):
        text(x, y, value, size, color, weight, "end")

    def divider(y):
        svg.append(f'<path d="M44 {y}h1192" stroke="{LINE}" stroke-width="2"/>')

    # The local bars start at zero and encode median full-clip time only.
    box(1, 1, 1278, local_bottom - 2, 30, "#ffffff", LINE)
    text(44, 60, title, 36, INK, 680)
    right(1236, 58, lang("ON DEVICE", "本机模型实测"), BLUE, 22, 650)
    count = lang("167 clips  ·  2.92 s average", "167 段录音，平均 2.92 秒") if chinese_audio else lang(
        "73 clips  ·  6.59 s average", "73 段录音，平均 6.59 秒")
    text(44, 105, count + lang("  ·  Warm models  ·  Full clips, excluding capture and insertion",
                              "  ·  模型已预热  ·  整段转写，不含收音与写入"), 23, GRAY)
    divider(132)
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

    # A distinct scale and visual mark prevent ranking inference time against final app edits.
    top = apps_top
    box(1, top, 1278, apps_bottom-top-1, 30, "#faf9ff", "#e2dff4")
    text(44, top+59, lang("Mac apps  /  Release to final text", "Mac 应用  /  从松键到最后一次写入"), 34, INK, 670)
    right(1236, top+57, lang("SEPARATE STUDY", "另一组测试，计时范围不同"), PURPLE, 22, 650)
    text(44, top+103, lang("SGLang Omni  ·  83 Mandarin and 67 English clips  ·  Echo and Doubao were not tested",
                           "SGLang Omni 团队  ·  普通话 83 段、英文 67 段合并统计  ·  未测试 Echo 和豆包输入法"), 23, GRAY)
    divider(top+128)
    text(44, top+169, lang("App", "应用"), 22, GRAY)
    text(264, top+169, lang("Configuration", "配置"), 22, GRAY)
    text(538, top+169, lang("Median to P95", "中位数至 P95"), 22, GRAY)
    right(1062, top+169, lang("Median", "中位数"), GRAY, 22)
    right(1236, top+169, "P95", GRAY, 22)
    for i, (name, en, cn, median, p95) in enumerate(APPS):
        y = top + 223 + 55*i
        text(44, y, name, 25, INK, 590)
        text(264, y, lang(en, cn), 24, GRAY)
        start, end = 538 + 69*median, 538 + 69*p95
        box(538, y-11, 380, 4, 2, "#e4e0f6")
        box(start, y-13, end-start, 8, 4, "#9983e9")
        box(end-2, y-19, 4, 20, 2, PURPLE)
        svg.append(f'<circle cx="{start:.2f}" cy="{y-9}" r="8" fill="{PURPLE}"/>')
        right(1062, y, f"{median:.2f} s", PURPLE, 25, 630)
        right(1236, y, f"{p95:.2f} s")
    divider(top+473)
    text(44, top+516, lang("Voxt team study  ·  9 Dec 2026  ·  Compare times within each panel only.",
                           "Voxt 开发团队于 2026 年 12 月 9 日发布。仅在本组内比较应用。"), 22, GRAY)
    if chinese_audio:
        # Observations during speech have no time axis. See the Leikeji source in Mandarin.md.
        top = apps_bottom + 20
        box(1, top, 1278, 207, 30, "#f5fbfb", "#cfe5e6")
        text(44, top+56, lang("Live text while speaking", "说话时，文字什么时候出现？"), 30, INK, 650)
        right(1236, top+54, lang("CHINESE DICTATION", "中文实时输入"), "#146e70", 22, 650)
        text(44, top+114, "Echo", 25, INK, 590)
        text(264, top+114, lang("Insert as You Speak shows live text and can revise earlier words offline.",
                                "「边说边输入」在 Mac 上实时出字，可根据后文修正前面的词，断网可用。"), 23, GRAY)
        text(44, top+168, lang("Doubao IME", "豆包输入法"), 25, INK, 590)
        text(264, top+168, lang("Leikeji observed a lag of about two characters. Final write time was not reported.",
                                "雷科技观察到实时文字约落后口述两个字，未报告松键到最终写入的耗时。"), 23, GRAY)
    svg.append("</g></svg>")
    output = key + (".zh-CN" if zh else "") + ".svg"
    (Path(__file__).parent / output).write_text("\n".join(svg)+"\n", encoding="utf-8")
