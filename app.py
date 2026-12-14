"""RunLog AI 2.0 的 Streamlit 主界面（深色运动风）。

功能顺序：
顶部状态（本周活跃 / 积分 / 徽章）→ 三种输入 → 最近记录与图表
→ 恢复提示 → AI 流式周报 → 分享卡片 → 积分兑换 → 底部状态栏。
所有状态保存在 st.session_state；不接数据库，不抓取外部数据。

运行:
    streamlit run app.py

快速自测（不启动界面）:
    python app.py --self-test
"""

from __future__ import annotations

import hashlib
import html
import sys
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Any

import pandas as pd
import streamlit as st

import analyzer
import card_generator
import rewards
from analyzer import AnalyzerError
from card_generator import CardGenerationError
from data_loader import (
    DataLoadError,
    add_manual_record,
    load_csv,
    parse_pasted_text,
    recent_sessions,
    to_text_summary,
    weekly_summary,
)

APP_DIR = Path(__file__).resolve().parent
SAMPLE_PATH = APP_DIR / "sample_data.csv"

ORANGE = "#FF6B1A"
ORANGE_LIGHT = "#FFAE70"

DATA_KEY = "rl2_df"
DATA_FP_KEY = "rl2_data_fp"
SOURCE_KEY = "rl2_source"
REPORT_KEY = "rl2_report"
WEEKLY_ERROR_KEY = "rl2_weekly_error"
CARD_PATH_KEY = "rl2_card_path"
CARD_ERROR_KEY = "rl2_card_error"
LEDGER_KEY = "rl2_lifetime_points"
REDEEMED_KEY = "rl2_redeemed"
REWARDS_OPEN_KEY = "rl2_rewards_open"
ANALYZED_KEY = "rl2_analyzed_sessions"
FLASH_KEY = "rl2_flash"
UPLOAD_DIGEST_KEY = "rl2_upload_digest"
UPLOAD_ERROR_KEY = "rl2_upload_error"
PASTE_ERROR_KEY = "rl2_paste_error"
MANUAL_ERROR_KEY = "rl2_manual_error"

TABLE_COLUMNS = ["日期", "距离km", "时长min", "平均心率", "配速"]


CSS = """
<style>
:root {
  --rl-bg: #080C10;
  --rl-panel: #141B21;
  --rl-panel-2: #10171D;
  --rl-text: #F4F0E8;
  --rl-muted: #91A0AA;
  --rl-line: rgba(255, 255, 255, 0.085);
  --rl-orange: #FF6B1A;
  --rl-orange-2: #FFAE70;
  --rl-lime: #CBF56C;
}
html, body, [class*="css"] {
  font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", "PingFang SC",
    "Hiragino Sans GB", "Microsoft YaHei", sans-serif;
}
.stApp {
  background:
    radial-gradient(ellipse 62rem 28rem at 93% -8%, rgba(255, 107, 26, 0.16), transparent 64%),
    radial-gradient(ellipse 40rem 24rem at -8% 26%, rgba(203, 245, 108, 0.04), transparent 62%),
    repeating-linear-gradient(135deg, rgba(255,255,255,0.012) 0 1px, transparent 1px 28px),
    var(--rl-bg);
  color: var(--rl-text);
}
header[data-testid="stHeader"] { background: transparent; }
#MainMenu { visibility: hidden; }
footer { visibility: hidden; }
.block-container {
  max-width: 800px;
  padding-top: 1.1rem;
  padding-bottom: 1.6rem;
}
.rl-brand { display: flex; align-items: center; gap: 0.8rem; }
.rl-logo {
  position: relative; display: grid; place-items: center; flex: 0 0 auto;
  width: 3rem; height: 3rem; border-radius: 14px;
  background: linear-gradient(145deg, #FF7A24, #F35B0D);
  color: #120D08; font-size: 1.65rem; font-weight: 900; line-height: 1;
  letter-spacing: -0.08em; box-shadow: 0 8px 24px rgba(255, 107, 26, 0.25);
}
.rl-logo i {
  position: absolute; right: 0.35rem; bottom: 0.35rem; width: 0.4rem;
  height: 0.4rem; border-radius: 50%; background: #10171D;
}
.rl-kicker {
  color: var(--rl-orange); font-size: 0.68rem; font-weight: 800;
  letter-spacing: 0.14em; line-height: 1.3;
}
.rl-title {
  margin: 0.12rem 0 0 !important; color: var(--rl-text) !important; font-size: 1.58rem !important;
  font-weight: 850 !important; line-height: 1.28 !important; letter-spacing: -0.025em;
}
.rl-lead {
  margin: 0.72rem 0 1rem; color: var(--rl-muted); font-size: 0.92rem;
  line-height: 1.65;
}
.rl-status-card {
  position: relative; overflow: hidden; margin: 0 0 1rem;
  padding: 1.15rem 1.1rem 1rem; border: 1px solid var(--rl-line);
  border-radius: 24px;
  background: linear-gradient(150deg, rgba(25, 35, 43, 0.97), rgba(13, 20, 25, 0.97));
  box-shadow: 0 16px 42px rgba(0, 0, 0, 0.2);
}
.rl-status-card::after {
  content: ""; position: absolute; right: -4rem; top: -5rem; width: 14rem;
  height: 14rem; border-radius: 50%; border: 1px solid rgba(255, 107, 26, 0.22);
  pointer-events: none;
}
.rl-status-top {
  position: relative; z-index: 1; display: flex; align-items: flex-start;
  justify-content: space-between; flex-wrap: wrap; gap: 0.9rem;
}
.rl-eyebrow {
  display: block; color: var(--rl-orange); font-size: 0.65rem;
  font-weight: 800; letter-spacing: 0.14em; line-height: 1.4;
}
.rl-active-line {
  margin-top: 0.35rem; color: var(--rl-text); font-size: 1.05rem;
  font-weight: 650; line-height: 1.25;
}
.rl-active-line strong {
  margin: 0 0.12rem; color: var(--rl-text); font-size: 2.55rem;
  font-weight: 850; letter-spacing: -0.055em; font-variant-numeric: tabular-nums;
  line-height: 1;
}
.rl-active-goal { display: block; margin-top: 0.3rem; color: var(--rl-muted); font-size: 0.8rem; font-weight: 500; }
.rl-points-block { text-align: right; }
.rl-points-label { display: block; color: var(--rl-muted); font-size: 0.8rem; line-height: 1.3; }
.rl-points-value {
  display: block; color: var(--rl-orange); font-size: 2.35rem; font-weight: 850;
  line-height: 1.1; letter-spacing: -0.04em; font-variant-numeric: tabular-nums;
}
.rl-points-note { display: block; margin-top: 0.18rem; color: var(--rl-muted); font-size: 0.7rem; }
.rl-progress {
  position: relative; z-index: 1; height: 0.55rem; margin: 0.95rem 0 0.8rem;
  overflow: hidden; border-radius: 999px; background: #26323B;
}
.rl-progress-fill {
  height: 100%; border-radius: 999px;
  background: linear-gradient(90deg, var(--rl-orange), var(--rl-lime));
}
.rl-status-foot {
  position: relative; z-index: 1; display: flex; align-items: center;
  justify-content: space-between; flex-wrap: wrap; gap: 0.4rem;
  color: var(--rl-muted); font-size: 0.78rem; line-height: 1.65;
}
.rl-badges { display: inline-flex; flex-wrap: wrap; align-items: center; gap: 0.35rem; }
.rl-badge {
  display: inline-flex; align-items: center; padding: 0.2rem 0.58rem;
  border: 1px solid rgba(255, 107, 26, 0.38); border-radius: 999px;
  background: rgba(255, 107, 26, 0.12); color: var(--rl-orange-2);
  font-size: 0.78rem; font-weight: 650; white-space: nowrap;
}
.rl-goal-note { color: var(--rl-lime); font-size: 0.76rem; font-weight: 700; }
.rl-goal-note.is-pending { color: var(--rl-muted); font-weight: 500; }

div[data-testid="stVerticalBlockBorderWrapper"] {
  border-color: var(--rl-line) !important;
  border-radius: 22px !important;
  background: linear-gradient(155deg, rgba(21, 29, 36, 0.97), rgba(13, 19, 24, 0.97));
  box-shadow: 0 12px 34px rgba(0, 0, 0, 0.18);
}
.rl-section-head {
  display: flex; align-items: flex-start; gap: 0.7rem; margin: 0 0 0.5rem;
}
.rl-step {
  display: inline-grid; place-items: center; flex: 0 0 auto;
  width: 2.05rem; height: 2.05rem; margin-top: 0.08rem; border-radius: 10px;
  border: 1px solid rgba(255, 107, 26, 0.25); background: rgba(255, 107, 26, 0.12);
  color: var(--rl-orange); font-size: 0.72rem; font-weight: 800; letter-spacing: 0.03em;
}
.rl-section-head h2 {
  margin: 0 !important; padding: 0 !important; color: var(--rl-text) !important;
  font-size: 1.19rem !important; font-weight: 800 !important;
  line-height: 1.4 !important; letter-spacing: -0.015em;
}
.rl-section-head p {
  margin: 0.16rem 0 0; color: var(--rl-muted); font-size: 0.82rem; line-height: 1.6;
}
.rl-loaded {
  display: flex; align-items: flex-start; gap: 0.48rem; margin: 0.7rem 0 0.1rem;
  padding: 0.62rem 0.75rem; border: 1px solid rgba(203, 245, 108, 0.15);
  border-radius: 12px; background: rgba(203, 245, 108, 0.055);
  color: #C4D2BA; font-size: 0.82rem; line-height: 1.6;
}
.rl-loaded-dot {
  flex: 0 0 auto; width: 0.42rem; height: 0.42rem; margin-top: 0.43rem;
  border-radius: 50%; background: var(--rl-lime);
}
.rl-loaded strong { color: var(--rl-text); font-weight: 650; }
.rl-range { margin: 0 0 0.55rem; color: var(--rl-muted); font-size: 0.84rem; line-height: 1.6; }
.rl-range strong { color: var(--rl-text); }
.rl-chart-title {
  display: flex; align-items: baseline; justify-content: space-between; gap: 0.5rem;
  margin: 0.75rem 0 0.15rem; color: var(--rl-text); font-size: 0.93rem; font-weight: 700;
}
.rl-chart-title small { color: var(--rl-muted); font-size: 0.69rem; font-weight: 500; letter-spacing: 0.04em; }
.rl-empty {
  margin-top: 0.8rem; padding: 1.4rem 1.1rem; text-align: center;
  border: 1px dashed rgba(255, 255, 255, 0.14); border-radius: 20px;
  background: rgba(20, 27, 33, 0.55); color: var(--rl-muted);
  font-size: 0.88rem; line-height: 1.75;
}
.rl-empty strong { display: block; margin-bottom: 0.18rem; color: var(--rl-text); font-size: 1rem; }
.rl-wallet {
  display: grid; grid-template-columns: repeat(3, minmax(0, 1fr)); gap: 0.55rem;
  margin: 0.25rem 0 0.65rem;
}
.rl-wallet > div {
  padding: 0.68rem 0.7rem; border: 1px solid var(--rl-line);
  border-radius: 13px; background: rgba(255, 255, 255, 0.025);
}
.rl-wallet span { display: block; color: var(--rl-muted); font-size: 0.72rem; }
.rl-wallet strong, .rl-wallet b { display: block; color: var(--rl-text); font-size: 1.35rem; line-height: 1.35; font-weight: 800; font-variant-numeric: tabular-nums; }
.rl-wallet > div:first-child strong { color: var(--rl-orange); }
.rl-reward {
  display: flex; align-items: center; justify-content: space-between; gap: 0.7rem;
  margin-top: 0.75rem; padding: 0.72rem 0.8rem 0.2rem;
  border-top: 1px solid var(--rl-line);
}
.rl-reward-main { min-width: 0; }
.rl-reward-main strong { display: block; color: var(--rl-text); font-size: 0.93rem; line-height: 1.5; }
.rl-reward-main span { display: block; color: var(--rl-muted); font-size: 0.76rem; line-height: 1.55; }
.rl-reward-cost { flex: 0 0 auto; color: var(--rl-orange-2); font-size: 1.1rem; font-weight: 800; white-space: nowrap; }
.rl-reward-cost small { font-size: 0.68rem; font-weight: 500; }
.rl-reward.is-owned .rl-reward-cost { color: var(--rl-lime); }
.rl-footer-note {
  padding: 1rem 0.3rem 0.2rem; text-align: center; color: #6F7E88;
  font-size: 0.7rem; line-height: 1.65;
}
.rl-bottombar {
  display: flex; align-items: center; justify-content: center; gap: 0.55rem;
  margin-top: 0.45rem; padding: 0.82rem 0.85rem; border: 1px solid var(--rl-line);
  border-radius: 15px; background: rgba(16, 24, 30, 0.88); color: #B9C5CB;
  font-size: 0.82rem; font-weight: 600; line-height: 1.5;
}
.rl-live {
  flex: 0 0 auto; width: 0.46rem; height: 0.46rem; border-radius: 50%;
  background: var(--rl-lime); box-shadow: 0 0 0 4px rgba(203, 245, 108, 0.1);
}

/* 原生 Streamlit 控件：大触控区、暗色、橙色强调 */
.stButton > button, .stDownloadButton > button, .stFormSubmitButton > button {
  min-height: 2.85rem; border-radius: 12px; font-weight: 700;
}
.stButton > button[kind="primary"] {
  min-height: 3.25rem; border-color: var(--rl-orange) !important;
  background: linear-gradient(135deg, #FF7A24, #FF5D12) !important;
  color: #160C05 !important; font-size: 1.02rem; font-weight: 850 !important;
  box-shadow: 0 8px 22px rgba(255, 107, 26, 0.2);
}
.stButton > button[kind="primary"]:hover {
  background: #FF8641 !important; border-color: #FF8641 !important; color: #160C05 !important;
}
.stButton > button[kind="secondary"] {
  border-color: #33414C; background: #172128; color: var(--rl-text);
}
.stButton > button[kind="secondary"]:hover {
  border-color: rgba(255, 107, 26, 0.65); background: #1D2831; color: var(--rl-orange-2);
}
.stButton > button:focus-visible, .stDownloadButton > button:focus-visible,
.stFormSubmitButton > button:focus-visible {
  outline: 3px solid rgba(255, 107, 26, 0.36) !important; outline-offset: 2px;
}
.stButton > button:disabled { color: #677680 !important; border-color: #24313A !important; background: #111A20 !important; }
.stDownloadButton > button {
  min-height: 3rem; border: 0 !important; background: linear-gradient(135deg, #FF7A24, #FF5D12) !important;
  color: #160C05 !important; font-weight: 800 !important;
}
.stDownloadButton > button:hover { background: #FF8641 !important; color: #160C05 !important; }
button[data-baseweb="tab"] {
  padding-top: 0.45rem; padding-bottom: 0.45rem; font-size: 0.93rem; font-weight: 650;
}
button[data-baseweb="tab"][aria-selected="true"] { color: var(--rl-orange) !important; }
div[data-baseweb="tab-highlight"] { background: var(--rl-orange); }
div[data-baseweb="tab-border"] { background: #26333C; }
div[data-testid="stFileUploaderDropzone"] {
  padding: 1rem 0.8rem; border: 1px dashed #3B4A55 !important; border-radius: 14px;
  background: rgba(9, 15, 20, 0.7) !important;
}
div[data-testid="stFileUploaderDropzone"] button { min-height: 2.8rem; border-radius: 11px; }
div[data-testid="stFileUploader"] small { line-height: 1.6; }
.stTextArea textarea, .stNumberInput input, .stDateInput input {
  font-size: 16px !important;
}
.stTextArea textarea {
  min-height: 165px; border-radius: 14px !important; background: #0B1218 !important;
  font-family: ui-monospace, SFMono-Regular, Consolas, "Liberation Mono", monospace !important;
  line-height: 1.65 !important;
}
div[data-baseweb="input"], div[data-baseweb="textarea"] {
  border-radius: 12px !important; border-color: #293742 !important; background: #0B1218 !important;
}
div[data-baseweb="input"]:focus-within, div[data-baseweb="textarea"]:focus-within {
  border-color: var(--rl-orange) !important; box-shadow: 0 0 0 3px rgba(255, 107, 26, 0.13) !important;
}
div[data-testid="stExpander"] { background: rgba(255,255,255,0.02); border-radius: 12px; }
div[data-testid="stExpander"] summary { font-size: 0.85rem; font-weight: 600; }
div[data-testid="stAlert"] { border-radius: 14px; font-size: 0.86rem; line-height: 1.65; }
div[data-testid="stCaptionContainer"] { color: var(--rl-muted); line-height: 1.65; }
[data-testid="stMarkdownContainer"] h2 {
  margin-top: 0.75rem; margin-bottom: 0.4rem; color: var(--rl-text);
  font-size: 1.22rem; line-height: 1.5; font-weight: 800; letter-spacing: -0.01em;
}
[data-testid="stMarkdownContainer"] h2 a { display: none !important; }
[data-testid="stMarkdownContainer"] p { line-height: 1.8; }
[data-testid="stMarkdownContainer"] li { line-height: 1.78; }
@media (max-width: 540px) {
  .block-container { padding-left: 0.8rem; padding-right: 0.8rem; padding-top: 0.8rem; padding-bottom: 1.25rem; }
  .rl-title { font-size: 1.36rem !important; }
  .rl-lead { font-size: 0.87rem; margin-bottom: 0.8rem; }
  .rl-status-card { padding: 1rem 0.92rem 0.88rem; border-radius: 21px; }
  .rl-active-line strong { font-size: 2.25rem; }
  .rl-points-value { font-size: 2.05rem; }
  .rl-section-head h2 { font-size: 1.12rem !important; }
  .rl-reward-main span { font-size: 0.72rem; }
  .rl-wallet { gap: 0.42rem; }
  .rl-wallet > div { padding: 0.6rem 0.55rem; }
  .rl-wallet strong, .rl-wallet b { font-size: 1.15rem; }
}
@media (max-width: 365px) {
  .rl-points-block { text-align: left; }
}
@media (prefers-reduced-motion: reduce) {
  *, *::before, *::after { transition-duration: 0.01ms !important; animation-duration: 0.01ms !important; }
}
</style>
"""


def _sha256(data: str | bytes) -> str:
    if isinstance(data, str):
        data = data.encode("utf-8")
    return hashlib.sha256(data).hexdigest()


def _fingerprint(df: pd.DataFrame) -> str:
    serialized = df.reset_index(drop=True).to_csv(index=False)
    return _sha256(serialized)[:16]


def _init_state() -> None:
    defaults: dict[str, Any] = {
        DATA_KEY: None,
        DATA_FP_KEY: "",
        SOURCE_KEY: "",
        REPORT_KEY: None,
        WEEKLY_ERROR_KEY: "",
        CARD_PATH_KEY: "",
        CARD_ERROR_KEY: "",
        LEDGER_KEY: 0,
        REDEEMED_KEY: [],
        REWARDS_OPEN_KEY: False,
        ANALYZED_KEY: 0,
        FLASH_KEY: "",
        UPLOAD_ERROR_KEY: "",
        PASTE_ERROR_KEY: "",
        MANUAL_ERROR_KEY: "",
    }
    for key, value in defaults.items():
        if key not in st.session_state:
            st.session_state[key] = value


def _flash(message: str) -> None:
    st.session_state[FLASH_KEY] = message


def _show_flash() -> None:
    message = st.session_state.get(FLASH_KEY)
    if message:
        st.success(message)
        st.session_state[FLASH_KEY] = ""


def _set_dataset(df: pd.DataFrame, source: str) -> None:
    """替换共享数据表，并清除与新数据绑定的报告/卡片状态。

    注意：积分台账和已兑换奖励不在这里清零，保证“积分不重置”。
    """
    st.session_state[DATA_KEY] = df.copy()
    st.session_state[DATA_FP_KEY] = _fingerprint(df)
    st.session_state[SOURCE_KEY] = source
    st.session_state[REPORT_KEY] = None
    st.session_state[WEEKLY_ERROR_KEY] = ""
    st.session_state[CARD_PATH_KEY] = ""
    st.session_state[CARD_ERROR_KEY] = ""
    st.session_state[ANALYZED_KEY] = 0


def _sync_points_ledger(df: pd.DataFrame | None) -> None:
    """把数据中自然周累计积分同步到只增不减的积分台账。

    同一份数据重复 rerun 不会重复加分；换数据时台账只保留较高值，
    不会因重新加载/跨周而突然变小。只有兑换奖励会减少可用积分。
    """
    if df is None:
        return
    try:
        earned = rewards.total_earned_points(df)
    except Exception:
        return
    ledger = int(st.session_state.get(LEDGER_KEY, 0) or 0)
    if earned > ledger:
        st.session_state[LEDGER_KEY] = earned


def _spent_points() -> int:
    return sum(rewards.REWARDS.get(name, 0) for name in st.session_state.get(REDEEMED_KEY, []))


def _available_points() -> int:
    return max(0, int(st.session_state.get(LEDGER_KEY, 0) or 0) - _spent_points())


def _set_document_language() -> None:
    """标记页面语言为中文，便于浏览器朗读并减少英文单位的误机翻。"""
    st.html(
        "<script>document.documentElement.lang = 'zh-CN';</script>",
        unsafe_allow_javascript=True,
    )


def _inject_styles() -> None:
    st.markdown(CSS, unsafe_allow_html=True)


def _section_heading(step: str, title: str, subtitle: str) -> None:
    st.markdown(
        '<div class="rl-section-head">'
        f'<span class="rl-step">{html.escape(step)}</span>'
        "<div>"
        f"<h2>{html.escape(title)}</h2>"
        f"<p>{html.escape(subtitle)}</p>"
        "</div></div>",
        unsafe_allow_html=True,
    )


def _render_brand() -> None:
    st.markdown(
        """
        <div>
          <div class="rl-brand">
            <div class="rl-logo" aria-hidden="true">R<i></i></div>
            <div>
              <div class="rl-kicker">RUNLOG AI  ·  WEEKLY FUEL</div>
              <div class="rl-title" role="heading" aria-level="1">运动训练日志智能分析助手</div>
            </div>
          </div>
          <p class="rl-lead">把这一周跑过的路，变成下一步的方向。</p>
        </div>
        """,
        unsafe_allow_html=True,
    )


def _render_status(df: pd.DataFrame | None) -> None:
    """顶部状态区：本周活跃、进度条、当前积分、已获徽章。"""
    active = rewards.weekly_active_days(df) if df is not None else 0
    goal = rewards.WEEKLY_GOAL_DAYS
    week_points = rewards.calc_points(active) if df is not None else 0
    ledger = int(st.session_state.get(LEDGER_KEY, 0) or 0)
    available = _available_points()
    redeemed = st.session_state.get(REDEEMED_KEY, [])
    badge_names = [name for name in rewards.BADGE_REWARDS if name in redeemed]
    if badge_names:
        badge_html = "".join(
            f'<span class="rl-badge">{html.escape(name)}</span>' for name in badge_names
        )
    else:
        badge_html = '<span class="rl-badge-empty">暂无 · 用积分兑换第一枚</span>'
    pct = min(100, int(round(active / goal * 100)))
    goal_note = "目标达成" if active >= goal else f"还差 {goal - active} 天"
    goal_class = "rl-goal-note" if active >= goal else "rl-goal-note is-pending"
    ledger_note = f"当前 {available} · 累计获得 {ledger} · 跨周不重置"

    st.markdown(
        f"""
        <section class="rl-status-card" aria-label="本周活跃、积分和徽章">
          <div class="rl-status-top">
            <div>
              <span class="rl-eyebrow">WEEKLY ACTIVE</span>
              <div class="rl-active-line">本周活跃 <strong>{active}</strong> 天<span class="rl-active-goal"> / 目标 {goal} 天</span></div>
            </div>
            <div class="rl-points-block">
              <span class="rl-points-label">当前积分</span>
              <span class="rl-points-value">{available}</span>
              <span class="rl-points-note">{html.escape(ledger_note)}</span>
            </div>
          </div>
          <div class="rl-progress" role="progressbar" aria-label="本周活跃目标进度"
               aria-valuemin="0" aria-valuemax="100" aria-valuenow="{pct}">
            <div class="rl-progress-fill" style="width: {pct}%"></div>
          </div>
          <div class="rl-status-foot">
            <div class="rl-badges"><span class="rl-mini-label">已获徽章</span>{badge_html}</div>
            <span class="{goal_class}">{goal_note} · 本周可得 +{week_points}</span>
          </div>
        </section>
        """,
        unsafe_allow_html=True,
    )


def _render_empty_state() -> None:
    st.markdown(
        '<div class="rl-empty"><strong>还没有训练数据</strong>'
        "上传 CSV、手动添加一条，或粘贴文本；也可以点「加载示例数据」直接体验完整周报。</div>",
        unsafe_allow_html=True,
    )


def _default_manual_date(df: pd.DataFrame | None) -> date:
    if df is None or df.empty:
        return datetime.now().date()
    latest = pd.Timestamp(df["date"].max()).date()
    return latest + timedelta(days=1)


def _build_table_df(recent: pd.DataFrame) -> pd.DataFrame:
    """整理最近 7 天训练记录为展示表格（固定五列）。"""
    if recent.empty:
        return pd.DataFrame(columns=TABLE_COLUMNS)
    return pd.DataFrame(
        {
            "日期": recent["date"].dt.strftime("%Y-%m-%d"),
            "距离km": recent["distance_km"].astype(float).round(2),
            "时长min": recent["duration_min"].astype(float).round(1),
            "平均心率": recent["avg_hr"].astype(float).round().astype(int),
            "配速": recent["pace_min_per_km"].astype(float).round(2),
        }
    ).reset_index(drop=True)


def _build_chart_data(summary: dict[str, Any]) -> tuple[pd.DataFrame, pd.DataFrame]:
    """从每日明细构造配速折线图与心率柱状图的数据表（只含训练日）。"""
    records: list[dict[str, Any]] = []
    for item in summary.get("每日明细", []):
        if item.get("是否休息") or item.get("配速") is None:
            continue
        try:
            day = pd.Timestamp(item["日期"])
            pace = float(item["配速"])
            hr = float(item["平均心率"]) if item.get("平均心率") is not None else None
        except (KeyError, TypeError, ValueError):
            continue
        records.append({"date": day, "pace": pace, "hr": hr})
    if not records:
        return pd.DataFrame(), pd.DataFrame()
    index = pd.DatetimeIndex([record["date"] for record in records], name="日期")
    pace_df = pd.DataFrame({"配速 (min/km)": [record["pace"] for record in records]}, index=index)
    hr_records = [record for record in records if record["hr"] is not None]
    hr_df = pd.DataFrame(
        {"平均心率 (bpm)": [record["hr"] for record in hr_records]},
        index=pd.DatetimeIndex([record["date"] for record in hr_records], name="日期"),
    )
    return pace_df, hr_df


def _render_input_card(df: pd.DataFrame | None) -> None:
    """共享数据表的三种入口：上传 CSV、手动添加、粘贴文本。"""
    with st.container(border=True, key="rl2_input_card"):
        _section_heading("01", "录入训练", "三种方式共用同一张数据表；上传/粘贴会替换，手动录入会追加。")

        if st.button("加载示例数据", key="rl2_load_sample", width="stretch"):
            try:
                sample_df = load_csv(SAMPLE_PATH)
            except DataLoadError as exc:
                st.error(f"示例数据加载失败：{exc}")
            else:
                _set_dataset(sample_df, "示例数据：sample_data.csv")
                st.session_state[UPLOAD_ERROR_KEY] = ""
                st.session_state[PASTE_ERROR_KEY] = ""
                st.session_state[MANUAL_ERROR_KEY] = ""
                _flash("已加载 14 天示例数据：最近 7 天活跃 5 天，配速下降和心率升高可作为疲劳信号观察。")
                st.rerun()

        csv_tab, manual_tab, paste_tab = st.tabs(["上传 CSV", "手动添加", "粘贴文本"])

        with csv_tab:
            uploaded = st.file_uploader(
                "选择 CSV 文件",
                type=["csv"],
                accept_multiple_files=False,
                key="rl2_csv_uploader",
                help="至少包含 date、distance_km、duration_min、avg_hr；pace_min_per_km 可省略，程序会自动计算。",
            )
            if uploaded is None:
                st.session_state.pop(UPLOAD_DIGEST_KEY, None)
                st.session_state[UPLOAD_ERROR_KEY] = ""
            else:
                payload = uploaded.getvalue()
                digest = _sha256(payload)
                if digest != st.session_state.get(UPLOAD_DIGEST_KEY):
                    st.session_state[UPLOAD_DIGEST_KEY] = digest
                    try:
                        incoming = load_csv(uploaded)
                    except DataLoadError as exc:
                        st.session_state[UPLOAD_ERROR_KEY] = str(exc)
                    else:
                        st.session_state[UPLOAD_ERROR_KEY] = ""
                        _set_dataset(incoming, f"CSV 文件：{uploaded.name}")
                        _flash(f"已上传并解析 {uploaded.name}。")
                        st.rerun()
            if st.session_state.get(UPLOAD_ERROR_KEY):
                st.error(st.session_state[UPLOAD_ERROR_KEY])
            st.caption(
                "CSV 表头：date,distance_km,duration_min,avg_hr,pace_min_per_km。"
                "配速列可省略；休息日距离和时长写 0，心率与配速留空。"
            )

        with manual_tab:
            manual_fp = st.session_state.get(DATA_FP_KEY) or "empty"
            with st.form("rl2_manual_form", border=False, clear_on_submit=False):
                c1, c2 = st.columns(2)
                manual_date = c1.date_input(
                    "日期",
                    value=_default_manual_date(df),
                    format="YYYY-MM-DD",
                    key=f"rl2_manual_date_{manual_fp}",
                )
                manual_hr = c2.number_input(
                    "平均心率（bpm）", min_value=30, max_value=240, value=150, step=1,
                    key="rl2_manual_hr",
                )
                c3, c4 = st.columns(2)
                manual_distance = c3.number_input(
                    "距离（km）", min_value=0.1, max_value=500.0, value=5.0, step=0.1,
                    format="%.2f", key="rl2_manual_distance",
                )
                manual_duration = c4.number_input(
                    "时长（min）", min_value=1.0, max_value=1440.0, value=30.0, step=0.5,
                    format="%.1f", key="rl2_manual_duration",
                )
                submitted = st.form_submit_button("添加记录", width="stretch")
            if submitted:
                try:
                    incoming = add_manual_record(
                        df if df is not None else None,
                        manual_date,
                        float(manual_distance),
                        float(manual_duration),
                        int(manual_hr),
                    )
                except DataLoadError as exc:
                    st.session_state[MANUAL_ERROR_KEY] = str(exc)
                else:
                    st.session_state[MANUAL_ERROR_KEY] = ""
                    date_text = manual_date.strftime("%Y-%m-%d") if hasattr(manual_date, "strftime") else str(manual_date)
                    _set_dataset(incoming, f"手动录入：{date_text}")
                    _flash(f"已添加 {date_text} 的训练记录，并自动计算配速。")
                    st.rerun()
            if st.session_state.get(MANUAL_ERROR_KEY):
                st.error(st.session_state[MANUAL_ERROR_KEY])
            st.caption("手动记录会追加到当前数据；配速 = 时长 ÷ 距离。")

        with paste_tab:
            pasted_text = st.text_area(
                "粘贴训练记录（每行一条）",
                key="rl2_paste_text",
                height=165,
                placeholder="2026-12-07,6.0,38.4,152\n2026-12-08,5.0,33.0,153",
            )
            if st.button("解析并载入", key="rl2_parse_paste", width="stretch"):
                try:
                    incoming = parse_pasted_text(pasted_text)
                except DataLoadError as exc:
                    st.session_state[PASTE_ERROR_KEY] = str(exc)
                else:
                    st.session_state[PASTE_ERROR_KEY] = ""
                    _set_dataset(incoming, "粘贴文本")
                    _flash(f"已解析并载入 {len(incoming)} 条记录。")
                    st.rerun()
            if st.session_state.get(PASTE_ERROR_KEY):
                st.error(st.session_state[PASTE_ERROR_KEY])
            st.caption(
                "每行：日期,距离km,时长min,心率。支持全角逗号、空格或制表符；"
                "可带一行表头，休息日写 0,0,0 或省略。"
            )

        if df is not None:
            source = html.escape(str(st.session_state.get(SOURCE_KEY, "训练数据")))
            rest_count = int(df["distance_km"].eq(0).sum())
            st.markdown(
                '<div class="rl-loaded"><span class="rl-loaded-dot"></span>'
                f"<span>当前数据：<strong>{source}</strong> · {len(df)} 条记录"
                f"（{len(df) - rest_count} 次训练，{rest_count} 个休息日）</span></div>",
                unsafe_allow_html=True,
            )

        with st.expander("格式说明与字段规则"):
            st.markdown(
                "**CSV**：第一行是表头，日期为 YYYY-MM-DD；"
                "pace_min_per_km 用十进制分钟/公里（如 6.15），也可以省略让程序计算。"
            )
            st.code(
                "date,distance_km,duration_min,avg_hr,pace_min_per_km\n"
                "2026-12-07,6.0,38.4,152,6.40\n"
                "2026-12-08,5.0,33.0,153,6.60",
                language="text",
            )
            st.markdown("**粘贴文本**：每行 4 列，配速由程序自动计算。")
            st.code("2026-12-07,6.0,38.4,152\n2026-12-08,5.0,33.0,153", language="text")
            st.caption(
                "“本周”统一指数据最新日期往前的 7 个自然日；示例数据截至 2026-12-13（周日），"
                "含 4 个休息日，以及 12 月 9 日到 10 日配速变慢、心率升高的疲劳信号。"
            )


def _render_data_card(summary: dict[str, Any], recent: pd.DataFrame) -> None:
    """最近 7 天数据表 + 配速趋势折线图 + 心率柱状图。"""
    table_df = _build_table_df(recent)
    pace_df, hr_df = _build_chart_data(summary)
    with st.container(border=True, key="rl2_data_card"):
        _section_heading("02", "本周记录与趋势", "配速自动计算；图表按天汇总，不用天天练也能看到趋势。")
        st.markdown(
            '<div class="rl-range">统计区间：<strong>'
            f"{html.escape(str(summary['开始日期']))} 至 {html.escape(str(summary['结束日期']))}"
            "</strong> · 以数据中的最新日期为终点</div>",
            unsafe_allow_html=True,
        )
        if recent.empty:
            st.info("最近 7 天没有训练记录，只有休息日。")
        else:
            st.dataframe(
                table_df,
                hide_index=True,
                width="stretch",
                key=f"rl2_history_table_{st.session_state.get(DATA_FP_KEY, '')}",
                column_config={
                    "日期": st.column_config.TextColumn("日期"),
                    "距离km": st.column_config.NumberColumn("距离km", format="%.2f"),
                    "时长min": st.column_config.NumberColumn("时长min", format="%.1f"),
                    "平均心率": st.column_config.NumberColumn("平均心率", format="%.0f"),
                    "配速": st.column_config.NumberColumn("配速", format="%.2f", help="单位：min/km"),
                },
            )
            st.caption("表格只列最近 7 天的训练记录；休息日未列出，但已计入周统计和恢复提示。手机端可在表格内左右滑动。")

        if pace_df.empty:
            st.info("暂无可绘制的训练数据。")
            return

        st.markdown(
            '<div class="rl-chart-title">配速趋势 <small>MIN/KM · 越低越快</small></div>',
            unsafe_allow_html=True,
        )
        st.line_chart(
            pace_df,
            color=ORANGE,
            height=220,
            width="stretch",
            y_label="min/km",
        )
        if not hr_df.empty:
            st.markdown(
                '<div class="rl-chart-title">心率变化 <small>AVG HEART RATE · BPM</small></div>',
                unsafe_allow_html=True,
            )
            st.bar_chart(
                hr_df,
                color="#FFA45C",
                height=215,
                width="stretch",
                sort=False,
                y_label="bpm",
            )


def _rewrite_report_state_after_stream(summary: dict[str, Any], report_text: str) -> None:
    st.session_state[REPORT_KEY] = report_text.strip()
    st.session_state[ANALYZED_KEY] = int(summary.get("训练次数", 0) or 0)
    st.session_state[WEEKLY_ERROR_KEY] = ""
    st.session_state[CARD_PATH_KEY] = ""
    st.session_state[CARD_ERROR_KEY] = ""


def _render_report_card(summary: dict[str, Any]) -> None:
    """点击按钮后用 st.write_stream() 逐块显示 DeepSeek 周报。"""
    with st.container(border=True, key="rl2_report_card"):
        _section_heading("03", "AI 周报", "DeepSeek 运动教练口吻：本周标签、数据分析、AI 诊断、下周建议。")
        clicked = st.button("生成周报", type="primary", key="rl2_generate_report", width="stretch")
        streamed_now = False

        if clicked:
            st.session_state[REPORT_KEY] = None
            st.session_state[WEEKLY_ERROR_KEY] = ""
            st.session_state[CARD_PATH_KEY] = ""
            st.session_state[CARD_ERROR_KEY] = ""
            st.session_state[ANALYZED_KEY] = 0
            stream_slot = st.empty()
            try:
                summary_text = to_text_summary(summary)
                stream = analyzer.generate_weekly_report(summary_text)
                with stream_slot.container():
                    result = st.write_stream(stream)
                if isinstance(result, str):
                    final_text = result
                elif isinstance(result, (list, tuple)):
                    final_text = "".join(str(part) for part in result)
                else:
                    final_text = "" if result is None else str(result)
                if not final_text.strip():
                    raise AnalyzerError("DeepSeek 没有返回周报内容，请稍后重试。")
            except AnalyzerError as exc:
                stream_slot.empty()
                st.session_state[WEEKLY_ERROR_KEY] = str(exc)
            except Exception as exc:
                stream_slot.empty()
                st.session_state[WEEKLY_ERROR_KEY] = f"生成周报时发生意外错误：{exc}"
            else:
                _rewrite_report_state_after_stream(summary, final_text)
                streamed_now = True

        if st.session_state.get(WEEKLY_ERROR_KEY):
            st.error(st.session_state[WEEKLY_ERROR_KEY])
        report = st.session_state.get(REPORT_KEY)
        if report:
            if not streamed_now:
                st.markdown(report)
            st.caption("以上内容由 DeepSeek 根据本地统计摘要生成，仅供训练参考，不构成医疗建议。")


def _render_share_card_section(summary: dict[str, Any]) -> None:
    """用 matplotlib 生成 1080×1440 的 PNG 周报卡片，并提供下载。"""
    with st.container(border=True, key="rl2_share_card"):
        _section_heading("04", "分享卡片", "把本周标签、关键数据和建议摘要画成一张 1080×1440 的深色橙色战报。")
        report = st.session_state.get(REPORT_KEY) or ""
        clicked = st.button(
            "生成分享卡片",
            key="rl2_generate_card",
            width="stretch",
            disabled=not bool(report),
        )
        if clicked and report:
            st.session_state[CARD_ERROR_KEY] = ""
            try:
                card_path = card_generator.generate_card(summary, report)
            except CardGenerationError as exc:
                st.session_state[CARD_PATH_KEY] = ""
                st.session_state[CARD_ERROR_KEY] = str(exc)
            else:
                st.session_state[CARD_PATH_KEY] = str(card_path)
        if st.session_state.get(CARD_ERROR_KEY):
            st.error(st.session_state[CARD_ERROR_KEY])
        if not report:
            st.caption("先生成 AI 周报，再生成分享卡片。")

        path_text = st.session_state.get(CARD_PATH_KEY) or ""
        if path_text:
            card_path = Path(path_text)
            if card_path.is_file():
                st.image(
                    str(card_path),
                    caption="RunLog AI 本周战报 · 1080 × 1440 PNG",
                    width="stretch",
                )
                safe_date = str(summary.get("结束日期", "weekly")).replace("/", "-")
                st.download_button(
                    "下载分享卡片",
                    data=card_path.read_bytes(),
                    file_name=f"runlog_weekly_{safe_date}.png",
                    mime="image/png",
                    key="rl2_download_card",
                    width="stretch",
                )
            else:
                st.session_state[CARD_PATH_KEY] = ""
                st.info("旧卡片文件已不存在，请重新点「生成分享卡片」。")


def _render_rewards_card() -> None:
    """积分钱包 + 「兑换奖励」按钮与兑换列表。"""
    ledger = int(st.session_state.get(LEDGER_KEY, 0) or 0)
    spent = _spent_points()
    available = _available_points()
    redeemed: list[str] = st.session_state.get(REDEEMED_KEY, [])
    with st.container(border=True, key="rl2_rewards_card"):
        _section_heading("05", "积分与奖励", "周活跃赚积分；恢复日只是提醒、不扣分。只有兑换成功才扣积分。")
        st.markdown(
            '<div class="rl-wallet">'
            f'<div><span>可用积分</span><strong>{available}</strong></div>'
            f'<div><span>累计获得</span><b>{ledger}</b></div>'
            f'<div><span>已使用</span><b>{spent}</b></div>'
            '</div>',
            unsafe_allow_html=True,
        )
        if st.button("兑换奖励", key="rl2_toggle_rewards", width="stretch"):
            st.session_state[REWARDS_OPEN_KEY] = not bool(st.session_state.get(REWARDS_OPEN_KEY, False))

        if st.session_state.get(REWARDS_OPEN_KEY, False):
            for index, (name, cost) in enumerate(rewards.REWARDS.items()):
                meta = rewards.REWARD_META.get(name, {})
                kind = {"badge": "徽章", "skin": "皮肤", "perk": "权益"}.get(meta.get("kind", ""), "奖励")
                description = html.escape(str(meta.get("description", "")))
                owned = name in redeemed
                can_afford = available >= cost
                state_text = "已兑换" if owned else ("可兑换" if can_afford else f"还差 {cost - available} 分")
                state_class = " is-owned" if owned else ""
                st.markdown(
                    f'<div class="rl-reward{state_class}">'
                    '<div class="rl-reward-main">'
                    f'<strong>{html.escape(name)} <small>· {kind}</small></strong>'
                    f"<span>{description} · {state_text}</span>"
                    "</div>"
                    f'<div class="rl-reward-cost">{cost}<small> 积分</small></div>'
                    "</div>",
                    unsafe_allow_html=True,
                )
                if owned:
                    label = "已兑换"
                elif can_afford:
                    label = f"兑换「{name}」"
                else:
                    label = "积分不足"
                if st.button(
                    label,
                    key=f"rl2_redeem_{index}",
                    width="stretch",
                    disabled=owned or not can_afford,
                ):
                    result = rewards.redeem(available, name)
                    if result.ok:
                        redeemed.append(name)
                        st.session_state[REDEEMED_KEY] = redeemed
                        extra = " 新徽章已点亮顶部状态区。" if name in rewards.BADGE_REWARDS else " 已记录到兑换列表。"
                        _flash(result.message + extra)
                        st.rerun()
                    else:
                        st.error(result.message)
            st.caption("每项奖励限兑换一次。积分按自然周累计，跨周不重置；只有兑换成功时扣分。")

        unlocked = [name for name in redeemed if name not in rewards.BADGE_REWARDS]
        if unlocked:
            st.caption("已解锁权益：" + "、".join(unlocked))


def _render_bottom_section() -> None:
    analyzed = int(st.session_state.get(ANALYZED_KEY, 0) or 0)
    st.markdown(
        '<div class="rl-footer-note">结果仅供训练参考，不替代医疗或专业教练意见。'
        "不按连续打卡奖励，恢复日也是计划的一部分。</div>",
        unsafe_allow_html=True,
    )
    st.markdown(
        '<div class="rl-bottombar"><span class="rl-live" aria-hidden="true"></span>'
        f'<span>AI 教练就绪 · 已分析 {analyzed} 次训练</span></div>',
        unsafe_allow_html=True,
    )


def main() -> None:
    st.set_page_config(
        page_title="RunLog AI 2.0 · 运动训练周报",
        page_icon="🏃",
        layout="centered",
        initial_sidebar_state="collapsed",
    )
    _inject_styles()
    _set_document_language()
    _init_state()

    df = st.session_state.get(DATA_KEY)
    _sync_points_ledger(df)
    _render_brand()
    _render_status(df)
    _show_flash()
    _render_input_card(df)

    # 输入成功时都会 st.rerun()，所以这里读取到的是当前共享数据表的稳定快照。
    df = st.session_state.get(DATA_KEY)
    if df is None:
        _render_empty_state()
        _render_bottom_section()
        return

    try:
        summary = weekly_summary(df)
        recent = recent_sessions(df).reset_index(drop=True)
    except DataLoadError as exc:
        st.error(f"已载入的数据无法汇总：{exc}")
        _render_bottom_section()
        return

    _render_data_card(summary, recent)
    recovery_message = rewards.check_recovery(df)
    if recovery_message:
        st.warning(recovery_message.removeprefix("⚠️ ").strip(), icon="⚠️")
    _render_report_card(summary)
    _render_share_card_section(summary)
    _render_rewards_card()
    _render_bottom_section()


def _run_self_test() -> None:
    """不启动 Streamlit 的快速自测：检查数据→展示/图表/奖励的纯逻辑。"""
    try:
        df = load_csv(SAMPLE_PATH)
        summary = weekly_summary(df)
        recent = recent_sessions(df).reset_index(drop=True)
        table_df = _build_table_df(recent)
        pace_df, hr_df = _build_chart_data(summary)
        if len(df) != 14:
            raise AssertionError("样例应有 14 条记录")
        if (summary["开始日期"], summary["结束日期"]) != ("2026-12-07", "2026-12-13"):
            raise AssertionError("样例本周统计区间应更新为 2026-12-07 至 2026-12-13")
        if (summary["总距离"], summary["平均配速"], summary["平均心率"], summary["训练次数"]) != (27.0, 6.73, 157, 5):
            raise AssertionError("样例周汇总指标不正确")
        if table_df.shape != (5, 5) or list(table_df.columns) != TABLE_COLUMNS:
            raise AssertionError("最近 7 天展示表格应为 5 行 5 列")
        if len(pace_df) != 5 or len(hr_df) != 5:
            raise AssertionError("配速图/心率图应各有 5 个训练日数据点")
        if rewards.weekly_active_days(df) != 5 or rewards.calc_points(5) != 80:
            raise AssertionError("活跃天数/积分档位不正确")
        if rewards.total_earned_points(df) != 160:
            raise AssertionError("样例两周累计积分应为 160")
        if not rewards.check_recovery(df) or "建议安排恢复日" not in rewards.check_recovery(df):
            raise AssertionError("样例应触发恢复日提示")
        if analyzer.BASE_URL != "https://api.deepseek.com" or analyzer.MODEL != "deepseek-chat":
            raise AssertionError("DeepSeek 接口配置不正确")
        if not card_generator.FONT_REGULAR_PATH.is_file():
            raise AssertionError("缺少分享卡片中文字体 assets/NotoSansSC-Regular.otf")
    except Exception as exc:
        raise SystemExit(f"[自测失败] {exc}") from exc

    print("[自测] app.py 2.0 通过：样例周汇总、5 行表格、折线/柱图数据、活跃积分、恢复提示、字体均正常。")
    print("[自测] 提示：完整交互请用 streamlit run app.py 启动；真实 DeepSeek 周报需要配置 API Key。")


if __name__ == "__main__":
    if "--self-test" in sys.argv[1:]:
        _run_self_test()
    else:
        main()
