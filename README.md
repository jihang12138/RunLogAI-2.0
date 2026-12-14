# RunLog AI 2.0 — 运动训练日志智能分析助手

> 把这一周跑过的路，变成下一步的方向。

**在线体验：** [runlogai-20-5qw2u5gz4tqb9cmddakznv.streamlit.app](https://runlogai-20-5qw2u5gz4tqb9cmddakznv.streamlit.app)  
**源码仓库：** [jihang12138/RunLogAI-2.0](https://github.com/jihang12138/RunLogAI-2.0)

RunLog AI 2.0 是一个部署在云端的运动训练日志分析工具。手机浏览器打开网址即可使用，支持 **上传 CSV、手动添加、粘贴文本** 三种输入，本地计算最近 7 天数据，并用 DeepSeek 生成带标签、数据分析、AI 诊断和下周建议的周报。还能生成 **1080×1440 分享卡片**，通过 **周活跃积分** 兑换徽章与权益。

数据和统计在应用进程内处理；只有本地生成的统计摘要会发给 DeepSeek，用户端不需要填写 API Key。

---

## 功能一览

| 区域 | 能做什么 |
|---|---|
| 顶部状态 | 本周活跃 N 天 / 目标 4 天、进度条、当前积分、已获徽章 |
| 三种输入 | 上传 CSV、手动添加一条、粘贴文本；共用同一张数据表，状态保存在 `st.session_state` |
| 记录与趋势 | 展示最近 7 天训练记录与自动计算的配速；配速趋势折线图 + 平均心率柱状图 |
| 恢复感知 | 最近 7 天内出现连续 3 天及以上训练时，显示「建议安排恢复日」提示 |
| AI 周报 | 点击「生成周报」，通过 `st.write_stream` 打字机式输出四段：本周标签、数据分析、AI 诊断、下周建议 |
| 分享卡片 | 点击「生成分享卡片」，用 matplotlib 生成深色 + 橙色的 1080×1440 PNG，可预览和下载 |
| 积分奖励 | 按周活跃赚积分；打开「兑换奖励」列表，扣分兑换徽章与权益 |
| 底部状态 | 「AI 教练就绪 · 已分析 N 次训练」 |

设计原则：**按周活跃计分，不做「连续打卡」奖励**。连续运动只用来触发恢复提醒，不额外加分；达到 5 个活跃日后积分封顶，不鼓励硬撑。

---

## 本地运行

要求：Python 3.10+（推荐 3.11 或 3.12）。

~~~powershell
cd RunLogAI
python -m venv .venv

# Windows PowerShell
.venv\Scripts\Activate.ps1
# macOS / Linux 改为：source .venv/bin/activate

python -m pip install --upgrade pip
python -m pip install -r requirements.txt
streamlit run app.py
~~~

如果 PowerShell 不允许激活脚本，也可以不激活，直接运行：

~~~powershell
.venv\Scripts\python.exe -m pip install -r requirements.txt
.venv\Scripts\python.exe -m streamlit run app.py
~~~

> 请从 `RunLogAI` 目录启动，这样 Streamlit 才会读到 `.streamlit/config.toml` 的深色运动风主题。

### 本地配置 API Key

本地运行时，在 `RunLogAI` 目录新建一个 `.env` 文件（它不会被提交到 GitHub）：

~~~dotenv
DEEPSEEK_API_KEY=sk-你的Key
~~~

也可以设置系统/终端环境变量 `DEEPSEEK_API_KEY`。读取顺序为：

1. 进程环境变量 `os.environ["DEEPSEEK_API_KEY"]`
2. 同目录 `.env`（通过 python-dotenv 加载，不覆盖已有环境变量）
3. Streamlit 的 `st.secrets`（云端部署时使用）

不要把真实 Key 写进代码、截图或 GitHub。没有配置 Key 时点击「生成周报」会显示中文配置指引，页面不会崩溃。

---

## 输入格式

### 1. 上传 CSV

表头固定，最后一列可省略（缺失时按 `时长 ÷ 距离` 自动算配速）：

~~~csv
date,distance_km,duration_min,avg_hr,pace_min_per_km
2026-12-07,6.0,38.4,152,6.40
2026-12-08,5.0,33.0,153,6.60
2026-12-10,0,0,,
~~~

- 日期：`YYYY-MM-DD`
- 距离：km；时长：min；心率：bpm
- 配速：十进制分钟/公里，例如 `6.15` 表示 6.15 分钟/公里，**不是 `6:15`**
- 休息日：距离和时长都写 `0`，心率和配速留空；也可以直接省略该日期
- 同时支持 UTF-8 与 Windows 常见的 GBK/GB18030 编码
- 上传 CSV 会**替换**当前共享数据

### 2. 手动添加

在「手动添加」标签页填写：日期、距离（km）、时长（min）、平均心率（bpm），点「添加记录」。

- 手动添加会**追加**一条记录到当前共享数据，不会清掉已有记录
- 会自动计算配速、按日期排序，并清除旧周报/旧卡片（需要重新生成）
- 同一天可以有多条训练记录，活跃天数只算 1 天

### 3. 粘贴文本

每行一条：`日期,距离km,时长min,心率`，例如：

~~~text
2026-12-07,6.0,38.4,152
2026-12-08,5.0,33.0,153
~~~

支持可选表头、全角逗号、空格或制表符、`#` 注释行、以及可选的第五列配速。粘贴文本会**替换**当前共享数据。

---

## 统计与奖励规则

### 统计口径

- **本周 / 最近 7 天**：以数据中的最新日期为终点，向前包含 7 个自然日。样例截至 2026-12-13（周日），所以「本周」是 2026-12-07 至 2026-12-13。
- **平均配速**：区间总时长 ÷ 总距离，不是日配速的简单平均。
- **平均心率**：按每次训练的时长加权。
- **活跃天数**：最近 7 天内有训练（距离 > 0）的不同日期数；同一天多练只算 1 天。
- **周报统计**：每日无训练记录的日期自动补为休息日。

### 积分规则（`rewards.calc_points`）

| 本周活跃天数 | 本周可得积分 | 说明 |
|---:|---:|---|
| 0 | 0 | — |
| 1 | 10 | 1 天 +10 |
| 2 | 20 | 每天 10 |
| 3 | 40 | 30 基础分 + 额外 10 |
| 4 | 50 | 3 天档 40 分再加 1 天 10 分 |
| 5 | 80 | 60 基础分 + 额外 20 |
| 6–7 | 80 | 封顶；多练不再加分，避免鼓励过度训练 |

**积分不重置**：`total_earned_points(df)` 把数据中的每个自然周（ISO 周，周一到周日）分别结算后累加。当前可用积分 = 累计积分台账 − 已兑换扣分；页面重跑、跨周和换数据不会让已获得的积分变小，只有兑换成功才扣分。为了让连续使用更稳，`app.py` 的台账在本次浏览器会话中只增不减。

### 奖励列表（`rewards.REWARDS`）

| 所需积分 | 奖励 | 类型 |
|---:|---|---|
| 50 | 坚持者🥉 | 徽章 |
| 100 | 自律达人🥈 | 徽章 |
| 200 | 运动狂人🥇 | 徽章 |
| 300 | 周报皮肤·暗夜版🎨 | 皮肤权益 |
| 500 | AI 教练深度点评一次 | 权益 |

每项奖励限兑换一次。前 3 项兑换后会显示在顶部的「已获徽章」；其他权益会显示在奖励区下方。

### 恢复提示

`rewards.check_recovery(df)` 会看最近 7 天：只要出现过连续 3 天及以上的训练，就返回恢复提示，页面显示 `st.warning`：

> ⚠️ 最近 7 天内出现连续 4 天训练，建议安排恢复日。恢复日和训练同样重要，休息不是断签。

它不会因为休息而扣积分，也不算「连续打卡」。

---

## 演示脚本（约 2 分钟）

1. 打开应用：「这是一个运动数据 AI 分析助手，支持上传、手动录入、粘贴文本，AI 出带标签和恢复建议的周报。」
2. 点「加载示例数据」：顶部显示 **本周活跃 5 天 / 目标 4 天、当前积分 160、目标达成、已获徽章（初始暂无）**；下方出现数据表、配速折线图、心率柱状图和恢复提示。
3. 点「生成周报」：DeepSeek 内容会逐字出现，分为「本周标签 → 数据分析 → AI 诊断 → 下周建议」，AI 诊断给出「疲劳」结论和理由（本示例）。
4. 点「生成分享卡片」：出现深色橙色的 1080×1440 周报卡片，向下可点「下载分享卡片」。
5. 点「兑换奖励」：兑换列表出现。160 积分可先兑换「坚持者🥉」（扣 50），再兑换「自律达人🥈」（扣 100）；顶部徽章和当前积分立即更新。之后再点任意未兑换奖励会看到积分不足/禁用。
6. 还可以演示三种输入：在「手动添加」里直接提交一条记录（会追加并自动算配速），或在「粘贴文本」里粘贴几行后解析；上传 CSV 会替换当前数据。
7. 结束语：「打卡按周活跃算，不鼓励天天练；连续超过 2 天会提醒恢复。手机浏览器打开就能用，不用装 App，数据在本地统计，只把摘要发给 AI。」

样例数据：2026-11-30 至 2026-12-13，共 14 天、10 次训练、4 个休息日；其中 12 月 9 日 → 12 月 10 日配速从 6.80 降到 7.25 min/km、心率从 160 升到 171 bpm，是明显的疲劳信号。最近 7 天（12-07 至 12-13）总跑量 27.00 km、平均配速 6.73 min/km、平均心率 157 bpm、5 次训练、5 个活跃日；自然周累计 160 积分，触发连续 4 天训练的恢复提示。

---

## 独立自测与验收

每个 Python 模块都能独立运行；在 `RunLogAI` 目录执行：

~~~powershell
python data_loader.py     # 读取样例，打印周汇总；应显示 27.00 km / 6.73 / 157 / 5 次
python analyzer.py        # 需有效 Key：流式打印四段中文周报；无 Key 会给出配置步骤
python card_generator.py  # 生成 1080×1440 PNG 卡片，并打印文件路径
python rewards.py         # 打印活跃天数、本周/累计积分、恢复提示、可兑换项
python app.py --self-test # 不启动网页，检查界面用到的数据/图表/奖励计算
streamlit run app.py      # 完整页面：三输入 → 图表 → 周报 → 卡片 → 兑换
~~~

说明：`streamlit run app.py` 是交互式服务，需在浏览器中体验；`app.py --self-test` 是同一文件提供的无界面自测入口。

验收时需要注意：

- Web 页面、图表、卡片和积分逻辑可完全离线验证。
- AI 周报需要可用 `DEEPSEEK_API_KEY`；没有 Key 时程序会清晰报错，不会假装生成了真实周报。
- 在 Streamlit Community Cloud 上，Key 只存在服务端的 Secrets，不会下发到用户浏览器。

---

## 部署到 Streamlit Community Cloud

1. **推 GitHub 公开仓库。** 建议让仓库根目录直接是 `RunLogAI` 的内容（`app.py`、`requirements.txt`、`.streamlit/`、`assets/` 都在根目录）。`.env`、`.venv/`、缓存不要提交。
2. 登录 [share.streamlit.io](https://share.streamlit.io)，点 **Create app / New app**，选择仓库与分支。
3. **Main file path** 填 `app.py`（如果仓库根目录的外面还有一层 `RunLogAI/`，就填 `RunLogAI/app.py`；同时确保 `requirements.txt` 在仓库根目录）。
4. 打开应用的 **Settings → Secrets**，填入：
   ~~~toml
   DEEPSEEK_API_KEY = "sk-你的真实Key"
   ~~~
5. 点 **Deploy**，等待构建完成，得到形如 https://xxx.streamlit.app 的网址。
6. 用手机浏览器打开这个网址即可使用。**用户端不需要填 Key，也不需要安装任何 App**。把网址发给别人时，别人同样不需要配置。

如果只把文件夹外的父目录推成仓库，请把 `requirements.txt` 放到仓库根目录，或让 Main file path 指向正确位置；最省事的方式是让 `RunLogAI` 的内容就是仓库根目录。

### 云端可能遇到的问题

| 现象 | 处理 |
|---|---|
| `缺少 DeepSeek API Key` | 在 Streamlit Cloud → Settings → Secrets 保存 `DEEPSEEK_API_KEY = "..."` 后重试；本地则检查 `RunLogAI/.env` |
| 401 认证失败 | Key 无效、过期或多了空格；重新复制并更新 Secrets |
| 402 余额不足 | 到 DeepSeek 开放平台查看余额 |
| 429 限流 | 等一会儿再生成 |
| 构建时报找不到模块 | 确认 `requirements.txt` 在仓库根目录；重试时选 Clear cache / Reboot |
| 中文卡片出现方框 | 确认 `assets/NotoSansSC-Regular.otf`、`NotoSansSC-Bold.otf` 已一起提交 |
| 图表不显示 | 最近 7 天没有训练记录时会显示提示而不是图；这是正常的「数据不足」状态 |
| Python 语法错误 | 要求 Python 3.10+；云端的 Advanced settings 可选 3.11/3.12 |

---

## 项目结构

~~~
RunLogAI/
├── app.py                    # Streamlit 主界面（深色运动风）
├── data_loader.py            # CSV / 粘贴解析、手动录入、周汇总、AI 摘要
├── analyzer.py               # DeepSeek Key 读取、流式周报、单次点评
├── card_generator.py         # matplotlib 1080×1440 分享卡片
├── rewards.py                # 周活跃、积分、恢复提示、兑换
├── sample_data.csv           # 14 天演示数据（含疲劳信号）
├── requirements.txt          # 6 个 Python 依赖
├── .streamlit/config.toml    # 深色运动风主题
├── .gitignore                # 忽略 .env / .venv / 缓存
├── assets/                   # 随项目分发的 Noto Sans SC 字体（PNG 中文渲染必需）
│   ├── NotoSansSC-Regular.otf
│   ├── NotoSansSC-Bold.otf
│   └── OFL-NotoSansSC.txt
└── README.md
~~~

依赖只有：`streamlit`、`pandas`、`numpy`、`openai`、`python-dotenv`、`matplotlib`（numpy 也由 matplotlib 使用）。没有向量库、embedding、数据库或其他重型框架。

`assets/` 中的 Noto Sans SC 字体来自开源字体项目，采用 SIL Open Font License 1.1；许可证文本随字体放在 `assets/OFL-NotoSansSC.txt`。这是为了在 Streamlit Cloud 的 Linux 环境里也能把中文正确画进 PNG，不需要额外安装系统字体。

---

## 隐私与已知边界

- 上传/粘贴/手动输入的记录只在应用进程内存中用 pandas 处理；**不写数据库，也不抓取外部数据**。
- 发送给 DeepSeek 的只有 `to_text_summary()` 生成的统计摘要（总距离、平均配速、平均心率、训练次数、每日汇总）；不发送原始 CSV、文件名或原始粘贴文本。分享卡片在本地生成，不调用 AI。
- API Key 由服务端读取，不写入页面 DOM、不返回给用户。
- 该项目按需求不接数据库。积分台账、已兑换清单、周报缓存保存在 `st.session_state`：在本次浏览器会话内切换标签、rerun、换数据不会重置积分；**整页刷新或重开浏览器会建立新会话**，累计积分会从当前数据重新结算，已兑换记录会清空。展示给别人前请知悉这一演示边界。
- AI 内容仅供训练参考，不构成医疗建议；恢复提示只基于连续训练天数，不替代专业判断。
- `review_single_session(session_text)` 仍保留在 `analyzer.py` 中，供后续单次点评入口复用；2.0 主页面按最终效果清单不包含该区域。

---

## 技术实现备注

- 周报为流式输出：`analyzer.generate_weekly_report()` 返回文本块迭代器，页面用 `st.write_stream()` 展示，并在完成后保存为 Markdown。
- 周报提示词要求四段二级标题：**本周标签 / 数据分析 / AI 诊断 / 下周建议**；标签带 emoji，AI 诊断必须给出「进步 / 疲劳 / 需休息」结论与理由，数据不足时写明「数据不足」。
- `card_generator.generate_card(summary, report_text, output_path=None)` 保存 1080×1440 PNG 并返回 `Path`；默认输出到系统临时目录，App 用 `st.download_button` 下载。
- 默认主题在 `.streamlit/config.toml` 定为 dark，并用少量自定义 CSS 做移动端优先的卡片、状态条和触控尺寸。
- 自测不需要网络；只有真实调用 DeepSeek 的两条路径（`python analyzer.py`、页面生成周报）需要 Key 和网络。
