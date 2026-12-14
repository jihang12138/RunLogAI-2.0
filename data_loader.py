"""RunLog AI 数据读取与本地汇总模块。

这个模块只负责本地数据处理：
1. 读取 CSV / 粘贴文本，并校验字段；
2. 统一日期、数值和配速格式；
3. 汇总最近 7 个自然日的训练数据；
4. 把汇总转换成发给 AI 的纯文字摘要。

约定：
- CSV 表头为 date,distance_km,duration_min,avg_hr,pace_min_per_km；
- pace_min_per_km 可以省略，程序会用 duration_min / distance_km 自动计算；
- 距离单位为 km，时长单位为 min，配速单位为 min/km，心率单位为 bpm；
- 休息日可把距离和时长都填 0，心率与配速留空；也可以直接省略休息日；
- “最近 7 天”以数据中最新的日期为终点，而不是以电脑当前日期为终点。
"""

from __future__ import annotations

import io
import math
import re
from collections.abc import Mapping
from pathlib import Path
from typing import Any

import pandas as pd


WEEK_DAYS = 7
DATE_COLUMN = "date"
DISTANCE_COLUMN = "distance_km"
DURATION_COLUMN = "duration_min"
HR_COLUMN = "avg_hr"
PACE_COLUMN = "pace_min_per_km"

# 前四列是必须提供的；配速列可以省略。
CORE_COLUMNS = [DATE_COLUMN, DISTANCE_COLUMN, DURATION_COLUMN, HR_COLUMN]
REQUIRED_COLUMNS = [*CORE_COLUMNS, PACE_COLUMN]
NUMERIC_COLUMNS = [DISTANCE_COLUMN, DURATION_COLUMN, HR_COLUMN, PACE_COLUMN]
CSV_HEADER_EXAMPLE = ",".join(REQUIRED_COLUMNS)


class DataLoadError(ValueError):
    """当 CSV、粘贴文本或汇总参数不符合约定时抛出，信息面向普通用户。"""


def _row_refs(mask: pd.Series, limit: int = 5) -> str:
    """把布尔掩码转成“第 2、3 条记录”这样的可读位置提示。"""
    positions = [
        str(index + 1)
        for index, flag in enumerate(mask.fillna(False).tolist())
        if bool(flag)
    ]
    if not positions:
        return "相关记录"
    shown = "、".join(positions[:limit])
    suffix = f" 等共 {len(positions)} 条" if len(positions) > limit else ""
    return f"第 {shown} 条记录{suffix}"


def _prepare_dataframe(df: pd.DataFrame) -> pd.DataFrame:
    """复制并清洗数据表；不修改调用方传入的 DataFrame。

    输入列名使用英文约定；返回的 DataFrame 固定为：
    date(datetime64), distance_km, duration_min, avg_hr, pace_min_per_km，
    按日期升序并按 0..n-1 重新编号。
    """
    if not isinstance(df, pd.DataFrame):
        raise DataLoadError("数据必须是 pandas DataFrame。请先使用 load_csv() 或 load_text()。")
    if df.empty:
        raise DataLoadError("没有可用的运动记录。请至少提供一条记录（只有表头不算数据）。")

    frame = df.copy()
    frame.columns = [str(column).replace("\ufeff", "").strip() for column in frame.columns]

    duplicated = [
        column for column in REQUIRED_COLUMNS if list(frame.columns).count(column) > 1
    ]
    if duplicated:
        raise DataLoadError(f"表头中有重复列：{', '.join(duplicated)}。每一列只能出现一次。")

    missing_core = [column for column in CORE_COLUMNS if column not in frame.columns]
    if missing_core:
        raise DataLoadError(
            f"缺少必要列：{', '.join(missing_core)}。"
            f"表头至少应包含 {','.join(CORE_COLUMNS)}；"
            f"完整表头示例：{CSV_HEADER_EXAMPLE}（pace_min_per_km 也可省略，程序会自动计算）。"
        )

    if PACE_COLUMN not in frame.columns:
        frame[PACE_COLUMN] = float("nan")

    frame = frame.loc[:, REQUIRED_COLUMNS].reset_index(drop=True)

    # ---- 日期：转成按天归一化的 Timestamp ----
    raw_dates = frame[DATE_COLUMN]
    blank_dates = raw_dates.isna() | raw_dates.astype("string").str.strip().eq("").fillna(False)
    if blank_dates.any():
        raise DataLoadError(
            f"{_row_refs(blank_dates)}的日期为空。日期请写成 YYYY-MM-DD，例如 2026-12-08。"
        )

    try:
        parsed_dates = pd.to_datetime(raw_dates, errors="coerce", format="mixed")
    except (TypeError, ValueError) as exc:
        raise DataLoadError(
            "日期列无法解析。请使用 YYYY-MM-DD 格式，例如 2026-12-08。"
        ) from exc

    bad_dates = parsed_dates.isna()
    if bad_dates.any():
        examples = "、".join(str(value) for value in raw_dates[bad_dates].head(3).tolist())
        raise DataLoadError(
            f"{_row_refs(bad_dates)}的日期无法识别（例如：{examples}）。"
            "请使用 YYYY-MM-DD 格式，例如 2026-12-08。"
        )

    try:
        if isinstance(parsed_dates.dtype, pd.DatetimeTZDtype):
            parsed_dates = parsed_dates.dt.tz_localize(None)
        parsed_dates = parsed_dates.dt.normalize()
    except (AttributeError, TypeError) as exc:
        raise DataLoadError("日期列格式不一致。请统一使用 YYYY-MM-DD，例如 2026-12-08。") from exc

    frame[DATE_COLUMN] = parsed_dates

    # ---- 数值列：空值保留，非数字字符串给出明确提示 ----
    for column in NUMERIC_COLUMNS:
        raw = frame[column]
        blank = raw.isna() | raw.astype("string").str.strip().eq("").fillna(False)
        converted = pd.to_numeric(raw, errors="coerce")
        bad = converted.isna() & ~blank
        if bad.any():
            examples = "、".join(
                f"“{value}”" for value in raw[bad].astype("string").head(3).tolist()
            )
            raise DataLoadError(
                f"{_row_refs(bad)}的 {column} 不是有效数字：{examples}。"
                "请只填写数字，例如 5.2；休息日的距离和时长都填 0，心率与配速留空。"
            )

        infinite = converted.notna() & (converted.abs() == float("inf"))
        if infinite.any():
            raise DataLoadError(f"{_row_refs(infinite)}的 {column} 数值过大，请检查是否填错单位。")
        frame[column] = converted.astype("float64")

    negative = pd.Series(False, index=frame.index)
    for column in NUMERIC_COLUMNS:
        negative = negative | frame[column].lt(0)
    if negative.any():
        raise DataLoadError(
            f"{_row_refs(negative)}有负数。距离、时长、心率和配速都不能为负数，请检查输入。"
        )

    # ---- 休息日：距离与时长都为 0（或同时留空）----
    distance_for_rest = frame[DISTANCE_COLUMN].fillna(0.0)
    duration_for_rest = frame[DURATION_COLUMN].fillna(0.0)
    rest = distance_for_rest.eq(0.0) & duration_for_rest.eq(0.0)
    partial_zero = (~rest) & (
        distance_for_rest.le(0.0) | duration_for_rest.le(0.0)
    )
    if partial_zero.any():
        raise DataLoadError(
            f"{_row_refs(partial_zero)}的距离或时长无效。"
            "训练记录的距离和时长都必须大于 0；休息日请把两项都填 0 或都留空（心率与配速也留空）。"
        )

    # 休息日不参与心率、配速统计；即使填了 0 也统一清为空值。
    frame.loc[rest, [DISTANCE_COLUMN, DURATION_COLUMN]] = 0.0
    frame.loc[rest, [HR_COLUMN, PACE_COLUMN]] = float("nan")

    # ---- 心率：训练日必须有意义明确的值 ----
    hr = frame[HR_COLUMN]
    missing_hr = (~rest) & hr.isna()
    if missing_hr.any():
        raise DataLoadError(
            f"{_row_refs(missing_hr)}是训练记录，但缺少 avg_hr（平均心率）。"
            "请填写 30–240 之间的整数，例如 148；休息日才可以把心率留空。"
        )
    bad_hr = (~rest) & hr.notna() & (hr.lt(30) | hr.gt(240))
    if bad_hr.any():
        raise DataLoadError(
            f"{_row_refs(bad_hr)}的 avg_hr（平均心率）超出合理范围。"
            "请填写 30–240 bpm 之间的数值，并确认没有把静息心率或最大心率填反。"
        )

    # ---- 配速：缺失时按 时长 ÷ 距离 计算 ----
    pace = frame[PACE_COLUMN]
    invalid_given_pace = (~rest) & pace.notna() & (pace.lt(1.5) | pace.gt(60))
    if invalid_given_pace.any():
        raise DataLoadError(
            f"{_row_refs(invalid_given_pace)}的 pace_min_per_km 不在 1.5–60 之间。"
            "配速单位是“分钟/公里”，请填写十进制数字，例如 6.15，而不是 6:15。"
        )

    missing_pace = (~rest) & pace.isna()
    computed_pace = frame[DURATION_COLUMN] / frame[DISTANCE_COLUMN]
    frame.loc[missing_pace, PACE_COLUMN] = computed_pace[missing_pace]

    invalid_calculated_pace = (~rest) & (
        frame[PACE_COLUMN].isna()
        | frame[PACE_COLUMN].lt(1.5)
        | frame[PACE_COLUMN].gt(60)
    )
    if invalid_calculated_pace.any():
        raise DataLoadError(
            f"{_row_refs(invalid_calculated_pace)}按“时长 ÷ 距离”算出的配速不在 1.5–60 min/km 内。"
            "请检查 distance_km 是否用了 km、duration_min 是否用了 min。"
        )

    frame = frame.sort_values(DATE_COLUMN, kind="mergesort").reset_index(drop=True)
    return frame.loc[:, REQUIRED_COLUMNS].copy()


def load_csv(path_or_buffer: Any) -> pd.DataFrame:
    """读取 CSV 文件路径或文件对象，并返回清洗后的训练数据。

    参数:
        path_or_buffer: 字符串路径、pathlib.Path，或带 read() 的文件对象
            （例如 io.BytesIO、Streamlit 的 UploadedFile）。

    返回:
        pandas.DataFrame，列为 date、distance_km、duration_min、avg_hr、
        pace_min_per_km。date 是 datetime64 类型；缺失或部分缺失的配速会
        通过 duration_min / distance_km 自动计算（保留小数，不提前四舍五入）。

    异常:
        DataLoadError: 文件为空、缺少列、日期/数字格式错误等情况都会抛出
        带中文说明的 DataLoadError，供界面直接展示给普通用户。
    """
    if isinstance(path_or_buffer, (str, Path)):
        path = Path(path_or_buffer).expanduser()
        if not path.exists():
            raise DataLoadError(f"找不到 CSV 文件：{path}。请检查路径和文件名是否正确。")
        if path.is_dir():
            raise DataLoadError(f"“{path}”是文件夹，不是 CSV 文件。请选择一个 .csv 文件。")
        display_name = path.name
    else:
        display_name = str(getattr(path_or_buffer, "name", "CSV"))

    def _read(encoding: str) -> pd.DataFrame:
        source = path_or_buffer
        if hasattr(source, "seek"):
            try:
                source.seek(0)
            except (OSError, AttributeError):
                pass
        return pd.read_csv(source, encoding=encoding)

    try:
        try:
            raw = _read("utf-8-sig")
        except UnicodeDecodeError:
            # Windows 上用 Excel 另存的 CSV 常是 GBK/GB18030，自动再试一次。
            try:
                raw = _read("gb18030")
            except UnicodeDecodeError as exc:
                raise DataLoadError(
                    f"无法识别文件“{display_name}”的文字编码。请在 Excel 中“另存为”→"
                    "“CSV UTF-8（逗号分隔）”，或把编码改为 UTF-8 后重新上传。"
                ) from exc
    except FileNotFoundError as exc:
        raise DataLoadError(f"找不到 CSV 文件：{path_or_buffer}。请确认文件仍然存在。") from exc
    except IsADirectoryError as exc:
        raise DataLoadError("上传的是一个文件夹，请选择具体的 .csv 文件。") from exc
    except pd.errors.EmptyDataError as exc:
        raise DataLoadError(
            f"CSV 文件“{display_name}”是空的。请至少保留表头和一条记录："
            f"{CSV_HEADER_EXAMPLE}。"
        ) from exc
    except pd.errors.ParserError as exc:
        raise DataLoadError(
            f"CSV 文件“{display_name}”格式无法解析：{exc}。"
            "请确认是逗号分隔的 CSV，并检查引号是否成对。"
        ) from exc
    except (OSError, PermissionError) as exc:
        raise DataLoadError(f"无法读取 CSV 文件“{display_name}”：{exc}。请确认文件未被占用。") from exc

    try:
        return _prepare_dataframe(raw)
    except DataLoadError as exc:
        raise DataLoadError(f"CSV 文件“{display_name}”校验失败：{exc}") from exc


def parse_pasted_text(text: str) -> pd.DataFrame:
    """解析粘贴的运动记录文本，返回与 load_csv() 相同结构的数据表。

    推荐每行一条，格式为“日期,距离km,时长min,心率”，例如：
        2026-12-08,5.2,32,148

    也支持：
    - 全角逗号“，”、制表符或空格分隔；
    - 可选的表头行（date / 日期 开头）；
    - 可选的第五列 pace_min_per_km；
    - 以 # 开头的注释行和空行；
    - 休息日写 0,0,0；不写休息日也可以。

    错误信息会尽量带上行号，方便在手机上定位。
    """
    if not isinstance(text, str) or not text.strip():
        raise DataLoadError("请先粘贴至少一条运动记录，或点“手动添加一条记录”。")

    rows: list[dict[str, Any]] = []
    errors: list[str] = []
    first_content_seen = False

    for line_number, raw_line in enumerate(text.splitlines(), start=1):
        line = raw_line.replace("\ufeff", "").strip()
        if not line or line.startswith("#"):
            continue

        if "," in line or "，" in line:
            parts = [part.strip() for part in re.split(r"[,，]", line)]
        elif "\t" in line:
            parts = [part.strip() for part in line.split("\t")]
        else:
            parts = line.split()

        # 只允许第一条非空内容是表头。
        if not first_content_seen:
            first_content_seen = True
            if parts and parts[0].lower() in {"date", "日期"}:
                continue

        if len(parts) == 4:
            columns = CORE_COLUMNS
        elif len(parts) == 5:
            columns = REQUIRED_COLUMNS
        else:
            errors.append(
                f"第 {line_number} 行有 {len(parts)} 列，应为 4 列（日期,距离,时长,心率）。"
                "例如：2026-12-08,5.2,32,148"
            )
            continue

        rows.append(dict(zip(columns, parts)))

    if errors:
        shown = "\n".join(f"- {item}" for item in errors[:5])
        more = f"\n- 另有 {len(errors) - 5} 行格式错误未列出。" if len(errors) > 5 else ""
        raise DataLoadError(f"粘贴文本格式有误：\n{shown}{more}")

    if not rows:
        raise DataLoadError("没有找到运动记录。请每行粘贴一条，例如：2026-12-08,5.2,32,148")

    raw_frame = pd.DataFrame(rows)
    try:
        return _prepare_dataframe(raw_frame)
    except DataLoadError as exc:
        raise DataLoadError(f"粘贴的运动记录校验失败：{exc}") from exc


def load_text(text: str) -> pd.DataFrame:
    """兼容旧名称的封装：与 parse_pasted_text(text) 完全等价。"""
    return parse_pasted_text(text)


def add_manual_record(
    df: pd.DataFrame | None,
    date: Any,
    distance: float,
    duration: float,
    hr: float,
) -> pd.DataFrame:
    """向数据表追加一条手动录入的训练记录，并返回新的 DataFrame。

    参数:
        df: 已有的清洗后 DataFrame；传 None 或空 DataFrame 表示从零开始。
        date: 训练日期，支持 date、datetime、pandas.Timestamp 或 YYYY-MM-DD 字符串。
        distance: 距离（km），必须大于 0；休息日请使用 0,0 的形式。
        duration: 时长（min），必须大于 0（休息日可同时填 0）。
        hr: 平均心率（bpm），训练日应在 30–240 之间。

    返回:
        追加并重新排序后的新 DataFrame；不修改传入的 df。配速会按
        duration / distance 自动计算。校验规则与 load_csv() 相同。
    """
    if df is not None and not isinstance(df, pd.DataFrame):
        raise DataLoadError("add_manual_record 的 df 必须是 DataFrame 或 None。")

    new_record = pd.DataFrame(
        [
            {
                DATE_COLUMN: date,
                DISTANCE_COLUMN: distance,
                DURATION_COLUMN: duration,
                HR_COLUMN: hr,
                PACE_COLUMN: float("nan"),
            }
        ]
    )
    incoming = _prepare_dataframe(new_record)

    if df is None or df.empty:
        return incoming

    existing = _prepare_dataframe(df)
    combined = pd.concat([existing, incoming], ignore_index=True)
    return _prepare_dataframe(combined)


def _weighted_avg_hr(group: pd.DataFrame) -> float | None:
    """按训练时长加权计算平均心率；没有可用数据时返回 None。"""
    valid = group[HR_COLUMN].notna() & group[DURATION_COLUMN].gt(0)
    if not valid.any():
        return None
    weights = group.loc[valid, DURATION_COLUMN]
    total_weight = float(weights.sum())
    if total_weight <= 0:
        return None
    return float((group.loc[valid, HR_COLUMN] * weights).sum() / total_weight)


def weekly_summary(df: pd.DataFrame) -> dict[str, Any]:
    """汇总数据中“最近 7 个自然日”的训练情况。

    时间范围以数据里最新的日期为终点，向前包含 7 个自然日（首尾都计入）。
    这样即使数据不是今天导出的，也能稳定总结最后一周。区间内没有训练记录的
    日期会补成休息日，因此“每日明细”固定有 7 项。

    计算口径:
        - 总距离：区间内距离之和（km）
        - 平均配速：区间总时长 ÷ 总距离（min/km），不是日配速的简单平均
        - 平均心率：按每次训练的时长加权，不是简单平均
        - 训练次数：区间内的训练记录条数（休息日不计）

    返回字典键:
        开始日期, 结束日期, 总距离, 平均配速, 平均心率, 训练次数, 每日明细
        “每日明细”每项含：日期、距离、时长、平均心率、配速、训练次数、是否休息。
        数值均四舍五入用于展示：距离/配速保留 2 位，时长保留 1 位，心率取整；
        区间内没有训练时，平均配速与平均心率为 None。
    """
    frame = _prepare_dataframe(df)
    end_date = frame[DATE_COLUMN].max().normalize()
    start_date = end_date - pd.Timedelta(days=WEEK_DAYS - 1)
    window = frame[(frame[DATE_COLUMN] >= start_date) & (frame[DATE_COLUMN] <= end_date)].copy()

    total_distance_raw = float(window[DISTANCE_COLUMN].sum())
    total_duration_raw = float(window[DURATION_COLUMN].sum())
    training_count = int(window[DISTANCE_COLUMN].gt(0).sum())

    avg_pace_raw = (
        total_duration_raw / total_distance_raw if total_distance_raw > 0 else None
    )
    avg_hr_raw = _weighted_avg_hr(window) if not window.empty else None

    grouped = {key.normalize(): group for key, group in window.groupby(DATE_COLUMN, sort=True)}
    details: list[dict[str, Any]] = []
    for offset in range(WEEK_DAYS):
        day = (start_date + pd.Timedelta(days=offset)).normalize()
        group = grouped.get(day)
        day_date = day.strftime("%Y-%m-%d")
        if group is None or group.empty:
            details.append(
                {
                    "日期": day_date,
                    "距离": 0.0,
                    "时长": 0.0,
                    "平均心率": None,
                    "配速": None,
                    "训练次数": 0,
                    "是否休息": True,
                }
            )
            continue

        day_distance = float(group[DISTANCE_COLUMN].sum())
        day_duration = float(group[DURATION_COLUMN].sum())
        day_count = int(group[DISTANCE_COLUMN].gt(0).sum())
        day_hr_raw = _weighted_avg_hr(group)
        details.append(
            {
                "日期": day_date,
                "距离": round(day_distance, 2),
                "时长": round(day_duration, 1),
                "平均心率": int(round(day_hr_raw)) if day_hr_raw is not None else None,
                "配速": round(day_duration / day_distance, 2) if day_distance > 0 else None,
                "训练次数": day_count,
                "是否休息": day_count == 0,
            }
        )

    return {
        "开始日期": start_date.strftime("%Y-%m-%d"),
        "结束日期": end_date.strftime("%Y-%m-%d"),
        "总距离": round(total_distance_raw, 2),
        "平均配速": round(avg_pace_raw, 2) if avg_pace_raw is not None else None,
        "平均心率": int(round(avg_hr_raw)) if avg_hr_raw is not None else None,
        "训练次数": training_count,
        "每日明细": details,
    }


def to_text_summary(summary: Mapping[str, Any]) -> str:
    """把 weekly_summary() 的结果转换成给 AI 的纯文字统计摘要。

    只输出汇总数字和每日汇总，不包含原始 CSV 行、文件名、姓名、设备等
    原始内容。返回值是可直接拼进 prompt 的中文字符串。
    """
    if not isinstance(summary, Mapping):
        raise ValueError("summary 必须是 weekly_summary() 返回的字典。")

    required_keys = ["开始日期", "结束日期", "总距离", "平均配速", "平均心率", "训练次数", "每日明细"]
    missing_keys = [key for key in required_keys if key not in summary]
    if missing_keys:
        raise ValueError(f"汇总缺少字段：{'、'.join(missing_keys)}。请先调用 weekly_summary(df)。")

    details = summary["每日明细"]
    if not isinstance(details, list) or not details:
        raise ValueError("汇总中的“每日明细”必须是非空列表，请重新调用 weekly_summary(df)。")

    avg_pace = summary["平均配速"]
    avg_hr = summary["平均心率"]
    pace_text = f"{float(avg_pace):.2f} min/km" if avg_pace is not None else "暂无（本区间没有有效训练）"
    hr_text = f"{int(avg_hr)} bpm" if avg_hr is not None else "暂无（本区间没有有效训练）"

    lines = [
        "RunLog AI 最近 7 天训练统计摘要（仅含本地计算的汇总值）",
        f"统计区间：{summary['开始日期']} 至 {summary['结束日期']}（以数据中的最新日期为终点）",
        f"总距离：{float(summary['总距离']):.2f} km",
        f"训练次数：{int(summary['训练次数'])} 次",
        f"平均配速：{pace_text}",
        f"平均心率：{hr_text}",
        "",
        "每日汇总：",
    ]

    for item in details:
        day = item.get("日期", "日期未知")
        count = int(item.get("训练次数", 0))
        if bool(item.get("是否休息")) or count == 0:
            lines.append(f"- {day}：休息日，无训练记录")
            continue

        distance = item.get("距离")
        duration = item.get("时长")
        heart_rate = item.get("平均心率")
        pace = item.get("配速")
        distance_text = f"{float(distance):.2f} km" if distance is not None else "暂无"
        duration_text = f"{float(duration):.1f} min" if duration is not None else "暂无"
        day_hr_text = f"{int(heart_rate)} bpm" if heart_rate is not None else "暂无"
        day_pace_text = f"{float(pace):.2f} min/km" if pace is not None else "暂无"
        lines.append(
            f"- {day}：训练 {count} 次；距离 {distance_text}；时长 {duration_text}；"
            f"平均心率 {day_hr_text}；配速 {day_pace_text}"
        )

    lines.extend(
        [
            "",
            "计算口径：平均配速 = 区间总时长 ÷ 总距离；平均心率 = 按每次训练时长加权；"
            "每日数据为当天所有记录的汇总。区间内没有训练的日子按休息日列出。",
        ]
    )
    return "\n".join(lines)


def recent_sessions(
    df: pd.DataFrame, days: int = WEEK_DAYS, include_rest: bool = False
) -> pd.DataFrame:
    """返回最近若干自然日内的逐条训练记录（按日期升序），供界面展示。

    默认只返回训练记录（距离 > 0），这样每一行都能交给单次点评；
    include_rest=True 时也返回零距离的休息日记录。
    """
    if not isinstance(days, int) or isinstance(days, bool) or days < 1:
        raise ValueError("days 必须是大于等于 1 的整数。")

    frame = _prepare_dataframe(df)
    end_date = frame[DATE_COLUMN].max().normalize()
    start_date = end_date - pd.Timedelta(days=days - 1)
    window = frame[(frame[DATE_COLUMN] >= start_date) & (frame[DATE_COLUMN] <= end_date)].copy()
    if not include_rest:
        window = window[window[DISTANCE_COLUMN] > 0].copy()
    return window.reset_index(drop=True)


def session_to_text(session: Mapping[str, Any] | pd.Series) -> str:
    """把一条训练记录转换成给 AI 的单次点评文字摘要。

    参数可以是 load_csv() 返回 DataFrame 中的一行（Series），
    也可以是含 date/distance_km/duration_min/avg_hr（以及可选 pace）的字典。
    只包含这一条记录的结构化统计值，不含原始文件内容。
    """
    if isinstance(session, pd.Series):
        record = session.to_dict()
    elif isinstance(session, Mapping):
        record = dict(session)
    else:
        raise DataLoadError("session 必须是 DataFrame 的一行或字典。")

    record.pop("是否休息", None)
    prepared = _prepare_dataframe(pd.DataFrame([record]))
    row = prepared.iloc[0]
    if float(row[DISTANCE_COLUMN]) <= 0:
        raise DataLoadError("这是休息日，没有可点评的训练记录。请选择一条距离大于 0 的记录。")

    date_text = pd.Timestamp(row[DATE_COLUMN]).strftime("%Y-%m-%d")
    return "\n".join(
        [
            "RunLog AI 单次训练统计摘要",
            f"日期：{date_text}",
            f"距离：{float(row[DISTANCE_COLUMN]):.2f} km",
            f"时长：{float(row[DURATION_COLUMN]):.1f} min",
            f"平均心率：{float(row[HR_COLUMN]):.0f} bpm",
            f"平均配速：{float(row[PACE_COLUMN]):.2f} min/km",
            "说明：只包含本次训练的结构化统计值，不含原始文件或其他原始数据。",
        ]
    )


def _self_test() -> None:
    """读取同目录的 sample_data.csv，打印汇总并检查关键计算结果。"""
    sample_path = Path(__file__).resolve().with_name("sample_data.csv")
    try:
        df = load_csv(sample_path)
        summary = weekly_summary(df)
        text_summary = to_text_summary(summary)
    except DataLoadError as exc:
        raise SystemExit(f"[自测失败] {exc}") from exc

    rest_count = int(df[DISTANCE_COLUMN].eq(0).sum())
    print(f"[自测] 已读取 {sample_path.name}：共 {len(df)} 天，{len(df) - rest_count} 次训练，{rest_count} 个休息日。")
    print()
    print(text_summary)
    print()

    def check(condition: bool, message: str) -> None:
        if not condition:
            raise AssertionError(message)

    try:
        check(len(df) == 14, "样例应恰好覆盖 14 天")
        check(summary["开始日期"] == "2026-12-07", "周汇总开始日期应为样例最近 7 天起点")
        check(summary["结束日期"] == "2026-12-13", "周汇总结束日期应为样例最新日期")
        check(len(summary["每日明细"]) == 7, "每日明细应补齐为 7 个自然日")
        check(math.isclose(summary["总距离"], 27.0, abs_tol=0.001), "7 天总距离应为 27.0 km")
        check(math.isclose(summary["平均配速"], 6.73, abs_tol=0.001), "7 天平均配速应为 6.73 min/km")
        check(summary["平均心率"] == 157, "7 天平均心率应为 157 bpm")
        check(summary["训练次数"] == 5, "7 天训练次数应为 5 次")
        training_days = [item for item in summary["每日明细"] if not item["是否休息"]]
        check(len(training_days) == 5, "每日明细中应有 5 个训练日")
        check(sum(item["训练次数"] for item in summary["每日明细"]) == 5, "每日训练次数之和应等于总次数")
        check("2026-12-07" in text_summary and "总距离：27.00 km" in text_summary, "文字摘要应包含统计区间和总距离")

        # 疲劳信号：12-10 比前一天更慢（配速更高），心率也更高。
        before = df[df[DATE_COLUMN] == pd.Timestamp("2026-12-09")].iloc[0]
        fatigue = df[df[DATE_COLUMN] == pd.Timestamp("2026-12-10")].iloc[0]
        check(fatigue[PACE_COLUMN] > before[PACE_COLUMN], "样例应包含配速下降的疲劳日")
        check(fatigue[HR_COLUMN] > before[HR_COLUMN], "样例应包含心率升高的疲劳日")

        # 不带配速列时，应按 时长 ÷ 距离 自动补齐配速。
        no_pace_csv = "date,distance_km,duration_min,avg_hr\n2026-12-08,5.2,32,148\n2026-12-09,3.0,20,155\n"
        no_pace_df = load_csv(io.StringIO(no_pace_csv))
        check(math.isclose(float(no_pace_df.iloc[0][PACE_COLUMN]), 32 / 5.2, abs_tol=1e-9), "缺失配速列时应自动计算 32 / 5.2")
        check(math.isclose(float(no_pace_df.iloc[1][PACE_COLUMN]), 20 / 3.0, abs_tol=1e-9), "缺失配速列时应自动计算 20 / 3.0")

        pasted = "2026-12-08,5.2,32,148\n2026-12-09,3.0,20,155\n"
        pasted_df = parse_pasted_text(pasted)
        check(len(pasted_df) == 2, "粘贴文本应解析出 2 条记录")
        check(math.isclose(float(pasted_df.iloc[1][PACE_COLUMN]), 20 / 3.0, abs_tol=1e-9), "粘贴文本缺少配速时应自动计算")
        session_text = session_to_text(pasted_df.iloc[0])
        check("2026-12-08" in session_text and "5.20 km" in session_text, "单次点评摘要应包含选中记录的日期和距离")

        # 2.0：手动追加不修改原表，自动计算配速，并保持日期排序。
        manual_df = add_manual_record(pasted_df, "2026-12-10", 4.0, 26.0, 150)
        check(len(manual_df) == 3 and len(pasted_df) == 2, "add_manual_record 应追加一行且不修改原表")
        check(math.isclose(float(manual_df.iloc[-1][PACE_COLUMN]), 6.5, abs_tol=1e-9), "手动记录应自动计算配速")
        check(manual_df[DATE_COLUMN].is_monotonic_increasing, "追加后应按日期升序排列")
        first_only = add_manual_record(None, "2026-12-11", 3.0, 18.0, 149)
        check(len(first_only) == 1 and math.isclose(float(first_only.iloc[0][PACE_COLUMN]), 6.0), "从空数据手动添加应得到一条记录")
        check(load_text(pasted).equals(pasted_df), "load_text 应保持兼容")
    except AssertionError as exc:
        raise SystemExit(f"[自测失败] {exc}") from exc

    print("[自测] 通过：区间、总距离、平均配速、平均心率、训练次数、每日明细、缺失配速自动计算均正确。")
    print("[自测] 疲劳信号: 2026-12-09 配速 6.80 / 心率 160 → 2026-12-10 配速 7.25 / 心率 171（明显变慢且心率升高）。")
    print("[自测] 2.0 手动录入/粘贴解析通过：追加一行并自动计算配速，原数据不修改。")


if __name__ == "__main__":
    _self_test()
