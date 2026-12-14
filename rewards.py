"""RunLog AI 的周活跃积分、恢复提示与奖励兑换逻辑。

设计原则（2.0）：
- 只用“本周活跃天数”计分，不按连续打卡天数计分；
- 连续运动只用来触发恢复提醒，超 2 天也不额外加分；
- 历史每个自然周的积分分别结算后累加，跨周不重置；
- 积分只通过 redeem() 兑换时扣除；奖品均为一次性兑换。

所有函数均为纯逻辑，不依赖 Streamlit、数据库或网络，可独立自测。
"""

from __future__ import annotations

from collections.abc import Iterable
from numbers import Integral
from typing import NamedTuple

import pandas as pd

from data_loader import _prepare_dataframe


WEEKLY_GOAL_DAYS = 4
RECOVERY_THRESHOLD_DAYS = 2  # 连续运动“超过”2 天（即 3 天及以上）时提醒

# 奖励常量：名称 → 所需积分。顺序即页面展示顺序。
REWARDS: dict[str, int] = {
    "坚持者🥉": 50,
    "自律达人🥈": 100,
    "运动狂人🥇": 200,
    "周报皮肤·暗夜版🎨": 300,
    "AI 教练深度点评一次": 500,
}

# 三类“徽章”会显示在顶部状态区；另外两项属于权益/皮肤。
BADGE_REWARDS: tuple[str, ...] = ("坚持者🥉", "自律达人🥈", "运动狂人🥇")

REWARD_META: dict[str, dict[str, str]] = {
    "坚持者🥉": {"kind": "badge", "description": "入门纪念徽章，送给开始认真记录训练的你。"},
    "自律达人🥈": {"kind": "badge", "description": "用周目标管理训练节奏的稳定实践者。"},
    "运动狂人🥇": {"kind": "badge", "description": "长期积累训练数据、重视恢复的进阶徽章。"},
    "周报皮肤·暗夜版🎨": {"kind": "skin", "description": "解锁暗夜运动风周报外观。"},
    "AI 教练深度点评一次": {"kind": "perk", "description": "记录一次深度点评权益，留给重要训练后的复盘。"},
}

# 本周活跃天数 → 本周可赚积分。
# 规则：1 天 10 分；达到 3 天为 30 基础分 + 额外 10 分（共 40）；
# 达到 5 天为 60 基础分 + 额外 20 分（共 80）；5 天后封顶，不鼓励硬撑。
# 4 天为 3 天档的 40 分再加 1 天 10 分，共 50 分。
POINTS_BY_ACTIVE_DAYS: dict[int, int] = {
    0: 0,
    1: 10,
    2: 20,
    3: 40,
    4: 50,
    5: 80,
    6: 80,
    7: 80,
}


class RedeemResult(NamedTuple):
    """redeem() 的返回值：是否成功、兑换后的剩余积分、中文说明。"""

    ok: bool
    remaining: int
    message: str


def _no_data(df: object) -> bool:
    return df is None or (isinstance(df, pd.DataFrame) and df.empty)


def _active_dates_in_window(df: pd.DataFrame, end: pd.Timestamp, days: int = 7) -> list:
    """返回 end 往前 days 个自然日窗口内，有训练（距离 > 0）的日期列表。"""
    start = end - pd.Timedelta(days=days - 1)
    mask = (
        df["date"].ge(start)
        & df["date"].le(end)
        & df["distance_km"].gt(0)
    )
    dates = df.loc[mask, "date"].dt.date.unique().tolist()
    return sorted(dates)


def weekly_active_days(df: pd.DataFrame | None) -> int:
    """统计最近 7 天窗口内有运动记录的天数（同一天多次训练只算 1 天）。

    窗口终点与 weekly_summary() 一致：数据里的最新日期（含休息日记录）。
    没有任何训练时返回 0；不会因为一天多练而多算活跃天数。
    """
    if _no_data(df):
        return 0
    frame = _prepare_dataframe(df)
    end = frame["date"].max().normalize()
    return len(_active_dates_in_window(frame, end, days=7))


def calc_points(active_days: int) -> int:
    """根据本周活跃天数计算“本周应得积分”。

    规则：
    - 活跃 1 天：+10；2 天：+20；
    - 活跃 3 天：30 基础分 + 额外 10 分 = 40；
    - 活跃 4 天：3 天档 40 分再加 1 天 10 分 = 50；
    - 活跃 5 天：60 基础分 + 额外 20 分 = 80；
    - 活跃 6–7 天仍为 80 分，封顶不再增加，避免用积分鼓励忽视恢复。

    该函数只计算“一个结算周期”的积分。累计不重置由调用方或
    total_earned_points() 负责：各自然周分别调用本函数后求和。
    """
    if isinstance(active_days, bool) or not isinstance(active_days, Integral):
        raise ValueError("active_days 必须是 0–7 的整数。")
    days = int(active_days)
    if days < 0 or days > 7:
        raise ValueError("active_days 必须在 0–7 之间（一周最多 7 天）。")
    return POINTS_BY_ACTIVE_DAYS[days]


def longest_consecutive_training_days(df: pd.DataFrame | None, within_days: int = 7) -> int:
    """返回最近 within_days 天窗口内，连续每天都有训练的最长天数。

    只用于恢复提醒，不会参与积分。缺失的日期（既不是训练日也不是休息日）
    按没有训练处理；同一天多条训练只计 1 天。
    """
    if _no_data(df):
        return 0
    if isinstance(within_days, bool) or not isinstance(within_days, Integral) or within_days < 1:
        raise ValueError("within_days 必须是正整数。")
    frame = _prepare_dataframe(df)
    end = frame["date"].max().normalize()
    dates = _active_dates_in_window(frame, end, days=int(within_days))
    longest = 0
    current = 0
    previous = None
    for day in dates:
        if previous is not None and (day - previous).days == 1:
            current += 1
        else:
            current = 1
        longest = max(longest, current)
        previous = day
    return longest


def check_recovery(df: pd.DataFrame | None) -> str | None:
    """检测最近 7 天窗口内的连续运动：超过 2 天时返回中文恢复提示。

    返回 None 表示无需特别提醒。该提示只与恢复有关，不作为积分或排名依据；
    休息日是计划的一部分，不应被当成“断签”。
    """
    streak = longest_consecutive_training_days(df, within_days=7)
    if streak > RECOVERY_THRESHOLD_DAYS:
        return (
            f"⚠️ 最近 7 天内出现连续 {streak} 天训练，建议安排恢复日。"
            "恢复日和训练同样重要，休息不是断签。"
        )
    return None


def total_earned_points(df: pd.DataFrame | None) -> int:
    """按自然周（ISO 周，周一到周日）汇总历史累计获得的积分。

    每个有训练的 ISO 周单独统计活跃天数、套用 calc_points()，然后求和。
    因此新一周开始时，旧周已经获得的积分仍在累计值里，不会被重置。
    """
    if _no_data(df):
        return 0
    frame = _prepare_dataframe(df)
    training = frame[frame["distance_km"].gt(0)].copy()
    if training.empty:
        return 0
    iso = training["date"].dt.isocalendar()
    training["_iso_year"] = iso["year"].to_numpy()
    training["_iso_week"] = iso["week"].to_numpy()
    per_week_days = training.groupby(["_iso_year", "_iso_week"])["date"].nunique()
    return int(sum(calc_points(int(count)) for count in per_week_days.to_list()))


def affordable_rewards(points: int) -> list[str]:
    """返回当前积分足以兑换的奖励名称（按 REWARDS 顺序）。"""
    if isinstance(points, bool) or not isinstance(points, Integral):
        raise ValueError("points 必须是整数。")
    return [name for name, cost in REWARDS.items() if int(points) >= cost]


def redeem(points: int, item: str) -> RedeemResult:
    """判断能否用积分兑换指定奖励，并返回剩余积分与中文消息。

    参数:
        points: 当前可用积分（非负整数）。
        item: REWARDS 中的奖励名称（含 emoji 的完整名称）。

    返回:
        RedeemResult(ok, remaining, message)。成功时 remaining = points - 价格；
        失败（奖励不存在 / 积分不足）时 remaining 保持原积分，ok=False。

    说明:
        兑换成功会“扣分”，但不会改动其他奖励；是否为一次性兑换、已经兑换过
        等由界面层根据已兑换清单记录。积分不重置：跨周累计由调用方保持。
    """
    if isinstance(points, bool) or not isinstance(points, Integral):
        return RedeemResult(False, 0, "积分必须是整数。")
    balance = int(points)
    if balance < 0:
        return RedeemResult(False, 0, "积分余额不能为负数。")
    if not isinstance(item, str) or not item.strip():
        return RedeemResult(False, balance, "请选择一个要兑换的奖励。")
    name = item.strip()
    if name not in REWARDS:
        return RedeemResult(False, balance, f"没有找到奖励“{name}”，请从兑换列表中选择。")
    cost = REWARDS[name]
    if balance < cost:
        return RedeemResult(
            False,
            balance,
            f"积分不足：兑换「{name}」需要 {cost} 分，当前 {balance} 分，还差 {cost - balance} 分。",
        )
    remaining = balance - cost
    return RedeemResult(
        True,
        remaining,
        f"兑换成功：{name}，已扣除 {cost} 积分，剩余 {remaining} 积分。",
    )


def _self_test() -> None:
    """用 sample_data.csv 打印活跃天数、积分、恢复提示和可兑换项并校验。"""
    from pathlib import Path
    from data_loader import load_csv

    sample = Path(__file__).with_name("sample_data.csv")
    try:
        df = load_csv(sample)
        active = weekly_active_days(df)
        week_points = calc_points(active)
        total_points = total_earned_points(df)
        recovery = check_recovery(df)
        affordable = affordable_rewards(total_points)
        result = redeem(total_points, "坚持者🥉")
    except Exception as exc:
        raise SystemExit(f"[自测失败] {exc}") from exc

    print(f"[自测] 最近 7 天活跃天数：{active} 天（同一天多练只算 1 天）。")
    print(f"[自测] 本周活跃积分：{week_points} 分（活跃 {active} 天对应的档位）。")
    print(f"[自测] 历史累计积分（自然周分别结算、不重置）：{total_points} 分。")
    print(f"[自测] 恢复提示：{recovery if recovery else '连续训练未超过 2 天，暂无恢复提醒。'}")
    print("[自测] 当前可兑换项：" + ("、".join(f"{name}（{REWARDS[name]} 分）" for name in affordable) or "暂无"))

    try:
        if active != 5:
            raise AssertionError("样例最近 7 天应有 5 个活跃日")
        if week_points != 80:
            raise AssertionError("5 个活跃日应得 80 分")
        if total_points != 160:
            raise AssertionError("样例两周各活跃 5 天，累计应为 160 分")
        if calc_points(0) != 0 or calc_points(1) != 10 or calc_points(3) != 40 or calc_points(4) != 50:
            raise AssertionError("积分档位计算不符合约定")
        if recovery is None or "建议安排恢复日" not in recovery or "连续 4 天" not in recovery:
            raise AssertionError("样例应有连续 4 天训练的恢复提示")
        if result.ok is not True or result.remaining != total_points - 50:
            raise AssertionError("坚持者徽章兑换应成功并扣 50 分")
        if not result.message.startswith("兑换成功"):
            raise AssertionError("兑换成功消息不完整")
        poor = redeem(30, "运动狂人🥇")
        if poor.ok or poor.remaining != 30 or "积分不足" not in poor.message:
            raise AssertionError("积分不足时不应扣分")
        if redeem(total_points, "不存在的奖励").ok:
            raise AssertionError("不存在的奖励不应兑换成功")
        if affordable != ["坚持者🥉", "自律达人🥈"]:
            raise AssertionError("160 分应可兑换 50/100 两档奖品")
        print(f"[自测] 兑换验证：{result.message}")
        print("[自测] 积分不重置：积分按自然周累计；只有兑换奖励时才扣分。")
    except AssertionError as exc:
        raise SystemExit(f"[自测失败] {exc}") from exc

    print("[自测] rewards.py 全部检查通过。")


if __name__ == "__main__":
    _self_test()

