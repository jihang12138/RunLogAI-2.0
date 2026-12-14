"""RunLog AI 分享卡片生成器（matplotlib）。

generate_card(summary, report_text) 会生成一张 1080×1440 的 PNG：
- 深色运动风背景，橙色主色；
- 标题、AI 周报标签、关键数据（跑量、配速、心率、次数、活跃天数）；
- 一小段配速走势、2–3 条建议摘要与品牌落款。

为了让 Streamlit Cloud 的 Linux 环境也能显示中文，项目自带
Noto Sans SC 字体（SIL Open Font License，见 assets/OFL-NotoSansSC.txt）。
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import tempfile
from collections.abc import Mapping
from pathlib import Path
from typing import Any

# Matplotlib 默认会把字体缓存写到用户目录；受限环境可能无法创建，提前指向可写临时目录。
_CONFIG_DIR = Path(tempfile.gettempdir()) / "runlog_ai_mplconfig"
_CONFIG_DIR.mkdir(parents=True, exist_ok=True)
os.environ.setdefault("MPLCONFIGDIR", str(_CONFIG_DIR))

import matplotlib  # noqa: E402

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
from matplotlib.font_manager import FontProperties  # noqa: E402
from matplotlib.patches import Circle, FancyBboxPatch, Rectangle  # noqa: E402

APP_DIR = Path(__file__).resolve().parent
FONT_REGULAR_PATH = APP_DIR / "assets" / "NotoSansSC-Regular.otf"
FONT_BOLD_PATH = APP_DIR / "assets" / "NotoSansSC-Bold.otf"

CARD_WIDTH = 1080
CARD_HEIGHT = 1440
CARD_DPI = 100
CARD_SIZE = (CARD_WIDTH, CARD_HEIGHT)

BG = "#080C10"
CARD = "#141B21"
CARD_ALT = "#1B242B"
ORANGE = "#FF6B1A"
ORANGE_LIGHT = "#FFAE70"
TEXT = "#F4F0E8"
MUTED = "#8F9CA5"
DARK = "#081015"
HAIRLINE = "#2A343B"

_EMOJI_RE = re.compile(r"[\U0001F000-\U0001FAFF\u2300-\u23FF\u2600-\u27BF\uFE0F\u200D\u20E3]")
_HEADING_RE = re.compile(r"(?m)^\s*#{1,6}\s+.*$")


class CardGenerationError(ValueError):
    """分享卡片生成失败时抛出，message 可直接展示给用户。"""


def _font(size: float, *, bold: bool = False) -> FontProperties:
    """读取项目自带的 Noto Sans SC；缺失时退回系统的中文无衬线字体。"""
    path = FONT_BOLD_PATH if bold else FONT_REGULAR_PATH
    if path.is_file():
        prop = FontProperties(fname=str(path))
    else:
        prop = FontProperties(
            family=[
                "Noto Sans CJK SC",
                "Noto Sans SC",
                "Microsoft YaHei",
                "PingFang SC",
                "WenQuanYi Zen Hei",
                "DejaVu Sans",
            ],
            weight="bold" if bold else "normal",
        )
    prop.set_size(size)
    return prop


def _strip_emoji(text: str) -> str:
    return _EMOJI_RE.sub("", text)


def _strip_markdown(text: str) -> str:
    """去掉 AI 输出里的常见 Markdown 符号，保守处理成纯文字。"""
    value = re.sub(r"[*_\x60]+", "", text)
    value = re.sub(r"^\s*#{1,6}\s*", "", value)
    value = re.sub(r"^\s*(?:[-*•]|\d+[.、)）])\s*", "", value)
    value = re.sub(r"\s+", " ", value).strip()
    return value.strip(" ：:")


def _get_section(report_text: str, heading: str) -> str:
    """取出以指定 Markdown 标题开头、到下一个标题之前的内容。"""
    match = re.search(r"(?m)^\s*#{1,6}\s*" + re.escape(heading) + r".*$", report_text)
    if not match:
        return ""
    rest = report_text[match.end():]
    next_heading = _HEADING_RE.search(rest)
    return rest[: next_heading.start()] if next_heading else rest


def _extract_tags(report_text: str) -> list[str]:
    """解析“本周标签”一节，最多返回 3 个去掉 emoji 的短标签。"""
    section = _get_section(report_text, "本周标签")
    if not section.strip():
        return ["本周训练记录"]

    joined_parts: list[str] = []
    for raw_line in section.splitlines():
        line = _strip_markdown(raw_line)
        line = re.sub(r"^本周标签\s*[：:]\s*", "", line)
        if line:
            joined_parts.append(line)
    tag_line = " · ".join(joined_parts).strip()
    tag_line = _strip_emoji(tag_line)
    parts = [part.strip(" ·•,，、/｜|") for part in re.split(r"\s*[·•｜|/]\s*", tag_line)]
    tags = [re.sub(r"\s+", " ", part).strip() for part in parts if part.strip()]
    if not tags:
        return ["本周训练记录"]
    return [tag[:14] + ("…" if len(tag) > 14 else "") for tag in tags[:3]]


def _extract_suggestions(report_text: str) -> list[str]:
    """解析“下周建议”一节的编号或项目符号，返回最多 3 条纯文字建议。"""
    section = _get_section(report_text, "下周建议")
    items: list[str] = []
    buffer: list[str] = []

    def flush() -> None:
        nonlocal buffer
        if buffer:
            value = " ".join(part for part in buffer if part).strip()
            if value:
                items.append(value)
            buffer = []

    for raw_line in section.splitlines():
        line = raw_line.strip()
        if not line:
            flush()
            continue
        marker = re.match(r"^(?:\d+[.、)）]|[-*•])\s+(.*)$", line)
        if marker:
            flush()
            buffer = [_strip_markdown(marker.group(1))]
        elif buffer:
            buffer.append(_strip_markdown(line))
        else:
            plain = _strip_markdown(line)
            if plain:
                items.append(plain)

    flush()
    cleaned = []
    for item in items:
        value = _strip_emoji(item)
        value = re.sub(r"\s+", " ", value).strip()
        if value:
            cleaned.append(value)
    if not cleaned:
        cleaned = ["继续记录训练，并按恢复提示安排休息日，让趋势判断更可靠。"]
    return cleaned[:3]


def _wrap(text: str, width: int, max_lines: int = 2) -> list[str]:
    """按中文字符视觉宽度折行；避免中文标点出现在行首。"""
    normalized = re.sub(r"\s+", " ", text).strip()
    punctuation = "，。；：！？、）】》」』…,.;:!?"
    lines: list[str] = []
    current = ""
    current_width = 0.0
    for char in normalized:
        char_width = 1.0 if ord(char) > 127 else 0.55
        over = current and current_width + char_width > width
        if over and char not in punctuation:
            lines.append(current.rstrip())
            current = "" if char.isspace() else char
            current_width = 0.0 if char.isspace() else char_width
        else:
            current += char
            current_width += char_width
    if current.strip():
        lines.append(current.rstrip())
    lines = [line for line in lines if line.strip()] or [""]
    if len(lines) > max_lines:
        kept = lines[:max_lines]
        tail = kept[-1].rstrip("，。；;、 ")
        kept[-1] = (tail[:-1] + "…") if len(tail) >= width else (tail + "…")
        lines = kept
    return lines


def _round_rect(
    ax: Any,
    x: float,
    y: float,
    width: float,
    height: float,
    *,
    facecolor: str,
    edgecolor: str = "none",
    linewidth: float = 0.0,
    radius: float = 26.0,
    alpha: float = 1.0,
    zorder: int = 1,
) -> None:
    patch = FancyBboxPatch(
        (x, y),
        width,
        height,
        boxstyle=f"round,pad=0,rounding_size={radius}",
        facecolor=facecolor,
        edgecolor=edgecolor,
        linewidth=linewidth,
        alpha=alpha,
        zorder=zorder,
    )
    ax.add_patch(patch)


def _num(summary: Mapping[str, Any], key: str) -> float | None:
    value = summary.get(key)
    if value is None:
        return None
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def _format_number(value: float | None, digits: int = 1) -> str:
    return "—" if value is None else f"{value:.{digits}f}"


def _validate_inputs(summary: Any, report_text: Any) -> tuple[Mapping[str, Any], str]:
    if not isinstance(summary, Mapping):
        raise CardGenerationError("summary 必须是 data_loader.weekly_summary() 返回的字典。")
    required = ["开始日期", "结束日期", "总距离", "平均配速", "平均心率", "训练次数", "每日明细"]
    missing = [key for key in required if key not in summary]
    if missing:
        raise CardGenerationError(f"周汇总缺少字段：{'、'.join(missing)}，无法生成分享卡片。")
    if not isinstance(report_text, str) or not report_text.strip():
        raise CardGenerationError("还没有周报内容。请先生成周报，再生成分享卡片。")
    return summary, report_text.strip()


def _default_output_path(summary: Mapping[str, Any], report_text: str) -> Path:
    payload = json.dumps(summary, ensure_ascii=False, sort_keys=True, default=str) + report_text
    digest = hashlib.sha256(payload.encode("utf-8")).hexdigest()[:16]
    output_dir = Path(tempfile.gettempdir()) / "runlog_ai_cards"
    output_dir.mkdir(parents=True, exist_ok=True)
    return output_dir / f"runlog_weekly_{digest}.png"


def generate_card(
    summary: Mapping[str, Any], report_text: str, output_path: str | Path | None = None
) -> Path:
    """把周汇总和 AI 周报画成 1080×1440 的深色橙色 PNG，并返回文件路径。

    参数:
        summary: weekly_summary(df) 返回的字典。
        report_text: generate_weekly_report() 拼接后的完整中文周报。
        output_path: 可选保存位置；默认写入系统临时目录下的 runlog_ai_cards/。

    返回:
        pathlib.Path，指向刚保存的 PNG 文件（1080×1440）。

    异常:
        CardGenerationError: 输入缺少必要字段、周报为空或绘图保存失败时抛出。
    """
    summary, report_text = _validate_inputs(summary, report_text)
    destination = Path(output_path) if output_path is not None else _default_output_path(summary, report_text)
    destination = destination.expanduser()
    try:
        destination.parent.mkdir(parents=True, exist_ok=True)
    except OSError as exc:
        raise CardGenerationError(f"无法创建分享卡片所在文件夹：{exc}") from exc

    tags = _extract_tags(report_text)
    suggestions = _extract_suggestions(report_text)
    total_distance = _num(summary, "总距离")
    avg_pace = _num(summary, "平均配速")
    avg_hr = _num(summary, "平均心率")
    sessions = int(summary.get("训练次数") or 0)
    daily = summary.get("每日明细") or []
    active_days = sum(
        1 for item in daily if isinstance(item, Mapping) and not bool(item.get("是否休息"))
    )

    fig = plt.figure(figsize=(10.8, 14.4), dpi=CARD_DPI, facecolor=BG)
    try:
        ax = fig.add_axes([0, 0, 1, 1])
        ax.set_xlim(0, CARD_WIDTH)
        ax.set_ylim(CARD_HEIGHT, 0)
        ax.axis("off")

        # 背景装饰：左侧橙色速度线 + 右上角跑道光环
        ax.add_patch(Rectangle((0, 0), 12, CARD_HEIGHT, facecolor=ORANGE, edgecolor="none", zorder=0))
        ax.add_patch(Circle((1110, 25), 355, facecolor=ORANGE, edgecolor="none", alpha=0.055, zorder=0))
        ax.add_patch(Circle((1110, 25), 290, facecolor="none", edgecolor=ORANGE, linewidth=2.5, alpha=0.32, zorder=0))
        ax.add_patch(Circle((1110, 25), 205, facecolor="none", edgecolor=ORANGE, linewidth=1.3, alpha=0.2, zorder=0))

        # 顶部品牌与日期
        ax.text(72, 50, "RUNLOG AI  ·  WEEKLY REPORT", fontproperties=_font(16.5, bold=True), color=ORANGE, va="top")
        start = str(summary.get("开始日期", "")).replace("-", ".")
        end = str(summary.get("结束日期", "")).replace("-", ".")
        ax.text(1008, 52, f"{start} — {end}", fontproperties=_font(15), color=MUTED, ha="right", va="top")
        ax.text(70, 92, "本周训练周报", fontproperties=_font(61, bold=True), color=TEXT, va="top")
        ax.text(74, 193, "把这一周跑过的路，变成下一步的方向。", fontproperties=_font(20), color=MUTED, va="top")

        # 标签胶囊
        x_cursor, y_cursor, pill_h, pill_gap = 72.0, 248.0, 54.0, 14.0
        for index, tag in enumerate(tags):
            fs = 20.0
            width = min(920.0, 44.0 + sum(1.0 if ord(ch) > 127 else 0.56 for ch in tag) * fs * 1.32)
            if x_cursor + width > 1010:
                x_cursor = 72.0
                y_cursor += pill_h + 10.0
            fill = ORANGE if index == 0 else "#2A1B10"
            text_color = DARK if index == 0 else ORANGE_LIGHT
            _round_rect(ax, x_cursor, y_cursor, width, pill_h, facecolor=fill, edgecolor="none", radius=27, zorder=2)
            ax.text(x_cursor + width / 2, y_cursor + pill_h / 2 + 1, tag,
                    fontproperties=_font(fs, bold=True), color=text_color, ha="center", va="center", zorder=3)
            x_cursor += width + pill_gap

        # 关键数据卡片
        top = 400.0
        # 大号橙色跑量卡
        _round_rect(ax, 72, top, 430, 365, facecolor=ORANGE, radius=30, zorder=1)
        ax.text(102, top + 28, "本周跑量", fontproperties=_font(21, bold=True), color="#2A1306", va="top")
        ax.text(96, top + 64, _format_number(total_distance, 1), fontproperties=_font(84, bold=True), color=DARK, va="top")
        ax.text(102, top + 191, f"KM  ·  {sessions} 次训练", fontproperties=_font(18.5, bold=True), color="#321606", va="top")

        goal = 4
        progress = max(0.0, min(1.0, active_days / goal))
        ax.text(102, top + 262, f"本周活跃 {active_days} / {goal} 天", fontproperties=_font(17.5, bold=True), color=DARK, va="top")
        ax.text(472, top + 262, "目标达成" if active_days >= goal else "继续积累", fontproperties=_font(15.5, bold=True), color="#321606", ha="right", va="top")
        _round_rect(ax, 102, top + 310, 370, 10, facecolor="#3A1A08", radius=5, alpha=0.28, zorder=2)
        if progress > 0:
            _round_rect(ax, 102, top + 310, 370 * progress, 10, facecolor=DARK, radius=5, zorder=3)

        # 右侧三张数据卡
        _round_rect(ax, 522, top, 486, 176, facecolor=CARD, edgecolor=HAIRLINE, linewidth=1.2, radius=24)
        ax.text(548, top + 22, "平均配速  ·  min/km", fontproperties=_font(18), color=MUTED, va="top")
        pace_text = _format_number(avg_pace, 2)
        ax.text(546, top + 55, pace_text, fontproperties=_font(53, bold=True), color=ORANGE_LIGHT, va="top")

        _round_rect(ax, 522, top + 192, 233, 173, facecolor=CARD, edgecolor=HAIRLINE, linewidth=1.2, radius=24)
        ax.text(545, top + 213, "平均心率", fontproperties=_font(16.5), color=MUTED, va="top")
        ax.text(543, top + 249, _format_number(avg_hr, 0), fontproperties=_font(43, bold=True), color=TEXT, va="top")
        ax.text(545, top + 314, "bpm", fontproperties=_font(15.5), color=MUTED, va="top")

        _round_rect(ax, 775, top + 192, 233, 173, facecolor=CARD, edgecolor=HAIRLINE, linewidth=1.2, radius=24)
        ax.text(798, top + 213, "训练次数", fontproperties=_font(16.5), color=MUTED, va="top")
        ax.text(796, top + 249, str(sessions), fontproperties=_font(43, bold=True), color=TEXT, va="top")
        ax.text(798, top + 314, "次", fontproperties=_font(15.5), color=MUTED, va="top")

        # 配速走势小图（7 天等距离排列；休息日不连线）
        chart_left, chart_right = 109.0, 983.0
        chart_top, chart_bottom = 838.0, 940.0
        ax.text(72, 787, "配速走势", fontproperties=_font(22, bold=True), color=ORANGE, va="top")
        ax.text(1008, 793, "MIN/KM  ·  越低越快", fontproperties=_font(13.5), color=MUTED, ha="right", va="top")
        daily_days = [item for item in daily if isinstance(item, Mapping)]
        slot = (chart_right - chart_left) / 6 if len(daily_days) >= 2 else 0
        xs, ys, labels = [], [], []
        valid_paces = [
            float(item["配速"]) for item in daily_days
            if item.get("配速") is not None and not item.get("是否休息")
        ]
        if valid_paces and daily_days:
            low, high = min(valid_paces), max(valid_paces)
            if abs(high - low) < 1e-6:
                low, high = low - 0.25, high + 0.25
            else:
                pad = (high - low) * 0.16
                low, high = low - pad, high + pad
            for index, item in enumerate(daily_days):
                xpos = chart_left + slot * index
                labels.append(str(item.get("日期", ""))[5:].replace("-", "."))
                if item.get("是否休息") or item.get("配速") is None:
                    ax.plot([xpos, xpos], [chart_top - 3, chart_top + 4], color=HAIRLINE, linewidth=2)
                    continue
                pace_val = float(item["配速"])
                ypos = chart_top + (pace_val - low) / (high - low) * (chart_bottom - chart_top)
                xs.append(xpos); ys.append(ypos)
            if xs:
                ax.plot([chart_left, chart_right], [chart_bottom + 1, chart_bottom + 1], color=HAIRLINE, linewidth=1.2, zorder=1)
                ax.fill_between(xs, ys, chart_bottom, color=ORANGE, alpha=0.08, zorder=1)
                ax.plot(xs, ys, color=ORANGE, linewidth=3.5, solid_capstyle="round", zorder=4)
                ax.scatter(xs, ys, s=70, facecolor=BG, edgecolor=ORANGE, linewidth=2.3, zorder=5)
                ax.scatter([xs[-1]], [ys[-1]], s=115, facecolor=ORANGE, edgecolor=BG, linewidth=2.5, zorder=6)
                ax.text(xs[-1] - 10, ys[-1] - 24, f"{float(valid_paces[-1]):.2f}",
                        fontproperties=_font(15, bold=True), color=ORANGE_LIGHT, ha="right", va="bottom")
            for index, label in enumerate(labels):
                ax.text(chart_left + slot * index, 949, label, fontproperties=_font(12.5),
                        color=(TEXT if (index < len(daily_days) and not daily_days[index].get("是否休息")) else MUTED),
                        ha="center", va="top")
        else:
            ax.text(72, 860, "暂无可绘制的配速数据", fontproperties=_font(20), color=MUTED, va="top")

        # 建议摘要
        ax.text(72, 1007, "下周建议", fontproperties=_font(28, bold=True), color=TEXT, va="top")
        ax.text(1008, 1015, "COACH NOTES", fontproperties=_font(13.5, bold=True), color=ORANGE, ha="right", va="top")
        y = 1059.0
        line_step = 32.0
        for index, suggestion in enumerate(suggestions[:3], start=1):
            lines = _wrap(suggestion, width=26, max_lines=2)
            ax.text(72, y - 2, f"{index:02d}", fontproperties=_font(20, bold=True), color=ORANGE, va="top")
            for line_index, line in enumerate(lines):
                ax.text(130, y + line_index * line_step, line, fontproperties=_font(20.5), color=TEXT, va="top")
            y += line_step * len(lines) + 9.0

        # 页脚
        ax.plot([72, 1008], [1345, 1345], color=HAIRLINE, linewidth=1.2)
        ax.text(72, 1365, "数据本地处理  ·  仅统计摘要发送给 AI", fontproperties=_font(15), color=MUTED, va="top")
        ax.text(1008, 1365, "RunLog AI 2.0", fontproperties=_font(15, bold=True), color=ORANGE, ha="right", va="top")

        fig.canvas.draw()
        fig.savefig(destination, dpi=CARD_DPI, facecolor=BG, edgecolor="none")
    except (OSError, ValueError) as exc:
        raise CardGenerationError(f"保存分享卡片失败：{exc}") from exc
    except Exception as exc:  # matplotlib 的绘图错误也给出可读中文
        raise CardGenerationError(f"绘制分享卡片时发生错误：{exc}") from exc
    finally:
        plt.close(fig)

    return destination


_SAMPLE_REPORT = """## 本周标签
耐力提升 🏃 · 疲劳预警 ⚠️

## 数据分析
本周总跑量 27.00 km，平均配速 6.73 min/km，平均心率 157 bpm。12 月 10 日配速变慢、心率升高。

## AI 诊断
**结论：疲劳**
12 月 10 日配速 7.25 min/km、平均心率 171 bpm，建议优先恢复。

## 下周建议
1. 先安排 1–2 天完全休息，观察疲劳是否缓解。
2. 下一次训练以 20–30 分钟轻松跑为主，不追配速。
3. 保证睡眠，若持续不适请咨询专业人士。
"""


def _self_test() -> None:
    """独立自测：读 sample_data.csv，生成一张卡片，并校验 PNG 尺寸。"""
    try:
        from data_loader import load_csv, weekly_summary
        df = load_csv(Path(__file__).with_name("sample_data.csv"))
        summary = weekly_summary(df)
        path = generate_card(summary, _SAMPLE_REPORT)
        image = plt.imread(path)
        height, width = image.shape[0], image.shape[1]
        if (width, height) != CARD_SIZE:
            raise AssertionError(f"卡片尺寸应为 1080×1440，实际 {width}×{height}")
        if path.stat().st_size < 40_000:
            raise AssertionError("生成的 PNG 文件过小，可能没有绘制成功")
    except CardGenerationError as exc:
        raise SystemExit(f"[自测失败] {exc}") from exc
    except Exception as exc:
        raise SystemExit(f"[自测失败] {exc}") from exc

    print(f"[自测] 分享卡片已生成：{path}")
    print(f"[自测] 尺寸 {width}×{height}，{path.stat().st_size / 1024:.1f} KB；中文标签/数据/建议已绘制。")
    print("[自测] 提示：要把卡片保存到指定位置，可调用 generate_card(summary, report_text, '卡片.png')。")


if __name__ == "__main__":
    _self_test()
