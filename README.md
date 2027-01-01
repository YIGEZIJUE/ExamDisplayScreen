# 考试信息大屏展示系统（ExamDisplayScreen）

[![CI](https://github.com/YIGEZIJUE/ExamDisplayScreen/actions/workflows/ci.yml/badge.svg)](https://github.com/YIGEZIJUE/ExamDisplayScreen/actions/workflows/ci.yml)
[![License: MIT](https://img.shields.io/badge/License-MIT-green.svg)](LICENSE)
[![Version](https://img.shields.io/badge/version-v6.0.0-blue.svg)](https://github.com/YIGEZIJUE/ExamDisplayScreen/releases/latest)

面向考场 / 教务场景的 Windows 大屏展示程序：录入考试安排，大屏自动显示数字时钟、实时天气和考试科目。
进行中的科目自动高亮，并展示剩余时间、下一场倒计时和进度条。支持**局域网集控**、**在线大屏看板**与**触屏操作**。

![大屏预览（深色主题）](docs/preview_dark.png)

> 其他主题：[浅色](docs/preview_light.png) · [护眼](docs/preview_green.png)

**目录** · [快速开始](#快速开始) · [功能](#功能) · [快捷键](#快捷键) · [集控](#集控部署) · [配置](#配置) · [开发](#开发与测试) · [FAQ](#常见问题)

---

## 快速开始

1. 到 [Releases](https://github.com/YIGEZIJUE/ExamDisplayScreen/releases/latest) 下载 `ExamDisplayScreen_v6.exe`
   （Windows 10 / 11 64 位，约 36 MB，免安装）。
2. 双击运行。程序会自动通过 UAC 请求管理员权限；点“否”也能以标准权限继续。
3. 点「新建考试」录入安排；也可以把 Excel / 微信里的多行内容直接粘到「批量粘贴」。
4. 选中考试 →「进入考试大屏」。`F11` 全屏，`Esc` 返回列表，`F12` 退出。
5. 需要天气时：设置 → 天气，填和风天气 API Key / Host；地区填城市名或 LocationID。

> 运行数据（`config.json`、`exam_data.db`、`app.log`）默认存在 exe 同目录；
> 目录不可写时会自动改存 `%LOCALAPPDATA%\ExamDisplayScreen`。

---

## 功能

### 大屏展示
- 大号数字时钟（对齐整秒刷新，12/24 小时制，可隐藏秒）、日期、实时天气和科目列表。
- 科目按「日期 → 开始时间」排序；进行中高亮并显示“● 考试中”，已结束置灰。
- 跨天科目（如 22:00–02:00）状态与剩余时间计算正确，列表里显示“次日 02:00”。
- 顶部摘要：当前科目与剩余时间；休息时段显示下一场和倒计时；全部结束显示结束语。
- 当前场次进度条、滚动公告、考场与备注、跨天提示。
- 展示范围可选：全部科目 / 今天 + 每日重复 / 当前场次 + 下一场。
- 字号按屏幕尺寸自动缩放（1080p = 100%，4K ≈ 200%，也可手动指定），支持选择输出显示器。
- 天气断网或出错时显示上次成功的缓存，不把配置错误投到大屏。

### 触屏与界面
- **触屏模式默认开启**：更大的按钮、输入框、复选框、滚动条和滑块，列表行高 ≥ 56 px；
  考试列表与科目列表可按住拖动滚动。桌面鼠标操作不受影响，可在 设置 → 大屏外观 关闭。
- 列表页右上角：「设置」「全屏 / 退出全屏」「退出」；集控模式下额外显示「在线大屏」或「同步」。
- 大屏页顶部：「← 返回考试列表」「全屏 / 退出全屏」「退出」与集控状态角标。
  全屏时按钮文字自动切换为「退出全屏」；**全屏时顶部栏仍然显示**，触屏也能直接返回、切换全屏或退出。
- 主题：深色 / 浅色 / 护眼，主色可选或自定义 `#RRGGBB`。
- 字号缩放 70%–170%（列表页），大屏额外叠加屏幕倍率。
- 模块显隐：时钟、日期、天气、科目列表可分别关闭；可设置大屏顶部标题与滚动公告。
- 不提供锁屏 / PIN / 自动跟随 / 防息屏：所有快捷键和按钮都即时生效。

### 考试管理
- 新建 / 修改 / 复制 / 删除考试，一场考试可包含多个科目（名称、日期、起止时间、考场、备注）。
- **表格直接编辑**：双击单元格即可修改，非法日期 / 时间会标红，保存时自动定位到出错行。
- **快速录入**：表单回车添加，日期与时间自动沿用上一条。
- **批量粘贴 / 剪贴板导入**：支持 `语文、数学、英语 2026-06-07 09:00-11:30 第3考场` 这类写法。
- 时间兼容 `08:30`、`8:30`、`8点30分`、`下午2:30`、全角 `０８：３０`；日期兼容 `2026-06-07`、`2026年6月7日` 等。
- 支持复制选中行（`Ctrl+D`）、多选删除（`Del`），实时统计科目数、总时长与跨天科目数。
- 列表支持按考试名称 / 科目 / 考场筛选，双击直接进入大屏；重名考试会友好提示。
- **更顺手的列表操作**：空白时显示引导页；右键有「进入大屏 / 修改 / 复制 / 删除」菜单；新建、修改、复制后自动选中对应考试。
- **误操作保护**：关闭有未保存修改的考试编辑会先确认；删除考试后可按 `Ctrl+Z` 撤销；筛选结果、总数和当前模式一目了然。

### 集控（局域网统一下发）
- 三种运行模式：独立运行 / **控制端**（本机提供 HTTP 服务）/ **显示端**（定时拉取并应用）。
- 下发内容：大屏外观、天气地区、全部考试数据与公告；可选是否连天气 Key/Host 一起下发。
- 考试使用稳定 `uid`，**只改外观不写数据库**；控制端改主题、改考试名后，显示端仍停在大屏。
- 可选令牌（`X-Token`，DPAPI 加密存储）、HMAC 签名与允许网段。
- **在线大屏看板**：查看每块屏的名称 / IP / 版本 / 当前考试 / 最后心跳，并远程「立即刷新 / 重载 / 切到指定考试」。
- 显示端同步失败会自动退避重试（间隔逐次翻倍，最长 300 秒）；控制端改端口 / 令牌 / 网段后自动重启服务。

### 权限与稳定性
- **启动自动提权**：非管理员时自动用 `ShellExecuteW("runas")` 通过 UAC 重新启动自己；
  取消 UAC 则以当前权限继续运行。可在「关于」查看当前权限。
- 单实例保护、开机自启（HKCU Run）、日志轮转（最多 2×512 KB）、未捕获异常兜底。
- 配置与数据 SQLite 持久化，数据库 schema v2 幂等迁移；天气 LocationID 按地区缓存。
- 天气 Key / Host 与集控令牌用 Windows DPAPI（当前用户）加密存储；换机无法解密时保留原密文。
- 大屏动画克制（淡入 / 状态闪烁），适合长时间运行。

---

## 快捷键

| 快捷键 | 功能 |
| --- | --- |
| `F11` | 全屏 / 退出全屏（按钮文字同步变化） |
| `Esc` | 大屏返回列表；不在大屏时退出全屏 |
| `F12` | 退出程序 |
| `Ctrl+,` | 打开设置 |
| `Ctrl+N` | 新建考试 |
| `Enter` | 列表中进入所选考试大屏；录入表单中添加到列表 |
| `Del` / `Ctrl+D` | 编辑表格中删除 / 复制选中行 |

---

## 集控部署

1. **控制端**（通常是教务电脑）
   - 设置 → 集控 → 模式选「控制端」，端口默认 `8765`，建议设置令牌；
   - 可选填写「允许网段」（如 `192.168.1.0/24`），保持「签名」开启；
   - 保存后服务立即启动；改端口 / 令牌 / 网段会自动重启服务；
   - 首次以控制端运行会弹 Windows 防火墙授权，请勾选“专用网络”并允许，否则显示端连不上。
2. **显示端**（每块大屏）
   - 设置 → 集控 → 模式选「显示端」，填控制端地址（如 `192.168.1.10:8765`）和同一令牌；
   - 同步间隔默认 60 秒，保存后立即同步一次；可点「立即测试连接」验证连通性（后台线程，不卡界面）。
3. **在线看板**
   - 控制端主界面点「在线大屏」，查看在线状态、当前考试与版本，并下发刷新 / 重载 / 切换考试。

注意事项：

- 显示端本地的手工修改会被下一次下发覆盖，显示端建议只用于展示；
- 不设令牌时同网段任何人都能读取快照（含考试安排，不含密钥，除非勾选“下发天气 Key”）；
- 集控建议只在可信局域网使用；跨网段 / 防火墙拦截时需在控制端放行端口。

---

## 配置

配置文件为 `config.json`，**常用项**：

| 字段 | 默认 | 说明 |
| --- | --- | --- |
| `ui.touch_mode` | `true` | 触屏模式：大按钮 / 大行高 / 可拖动滚动 |
| `ui.theme` / `ui.accent` | `dark` / `""` | 深色 / 浅色 / 护眼，自定义主色 |
| `ui.banner` / `ui.notice` | `""` | 大屏顶部标题 / 滚动公告 |
| `ui.screen` / `ui.display_scale` | `""` / `auto` | 输出显示器 / 字号倍率（`auto` 按屏幕） |
| `ui.display_mode` | `all` | 展示范围：`all` / `today` / `next` |
| `fullscreen` / `auto_enter_display` | `true` / `false` | 启动全屏 / 启动后自动进入考试大屏 |
| `weather_location` | `北京` | 和风天气地区（城市名或 LocationID） |
| `control.mode` | `standalone` | `standalone` / `server` / `client` |

完整字段（天气、主题、屏幕、集控、签名、网段等）见 [docs/config.md](docs/config.md)。
配置支持带 BOM 的 UTF-8；未知字段不会被写入；敏感字段换机无法解密时会保留原密文，只有显式清空才删除。

---

## 开发与测试

要求：Windows 10 / 11 64 位、Python 3.10+（开发环境用 3.11）。

```powershell
pip install -r requirements.txt      # 运行依赖：PySide6-Essentials
python main.py                       # 从源码启动（同样会自动请求管理员权限）
```

```powershell
# 测试（没有显示器时必须设 offscreen）
$env:QT_QPA_PLATFORM = "offscreen"
python -m unittest discover -s tests -v
ruff check .                         # 需要：pip install -r requirements-dev.txt
```

共 92 项用例：`test_core`（时间、数据、配置、集控）、`test_gui`（离屏界面与操作流程）、
`test_v5`（集控/触屏/提权等）、`test_v6`（大屏摘要、进度与科目文案的纯逻辑）。

打包（需先 `pip install -r requirements-dev.txt` 安装 PyInstaller）：

```powershell
powershell -ExecutionPolicy Bypass -File .\build.ps1
# 指定名称 / 输出目录 / 文件夹版（免解包，适合受限电脑）
powershell -File .\build.ps1 -Name ExamDisplayScreen_v6 -Dist D:\发布目录
powershell -File .\build.ps1 -Mode onedir
```

打包脚本会读取 `app/version.py` 的版本号、生成 Windows 版本资源并带图标打包，同时先跑完离屏测试。
默认产物为 `ExamDisplayScreen_v6.exe`。

**关于单文件解包目录**

单文件版会把内部文件解包到 `%LOCALAPPDATA%\_MEIxxxx`（PyInstaller 不会递归创建父目录，
所以不用 `%LOCALAPPDATA%\ExamDisplayScreen\runtime`）。程序启动时会在当前解包目录写入
`.exam_display_runtime` 标记，并清理上次异常退出残留的带标记目录，不会误删其它 PyInstaller 程序的目录。
若连 `%LOCALAPPDATA%` 也不可写 / 不可执行，请改用 `-Mode onedir` 文件夹版。

**目录结构**

```
app/      核心层（不依赖 Qt）：时间/场次/展示文案、数据库、配置、天气、集控、自动提权
ui/       界面层：
           mainwindow.py       协调层（计时器、天气/集控后台任务、页面切换）
           exam_list_page.py   列表页（筛选、空状态、右键菜单、主操作）
           display_page.py     大屏页（时钟/摘要/科目卡片/天气渲染）
           dialogs.py          考试编辑        settings_dialog.py  设置
           clients.py / about.py / theme.py / common.py
tests/    核心 + 界面测试（离屏可跑）
tools/    图标、版本资源生成脚本          docs/  截图、配置说明、更新背景
assets/   应用图标
```

更详细的目录职责与改动约定见 [AGENTS.md](AGENTS.md)。

---

## 常见问题

**Q：启动时为什么弹 UAC？不想用管理员可以吗？**

v5.4 起启动时若当前不是管理员，会自动请求 UAC 以管理员身份重新启动；若程序已在运行，会直接提示而不会再多弹 UAC。
点“否”即可按标准权限继续运行。
调试或不想弹 UAC 时可设环境变量 `EXAM_DISPLAY_NO_ELEVATE=1`。程序本身只需要用户目录的写权限。

**Q：是否有锁屏 / PIN / 自动跟随 / 防息屏？**

没有。这些“无人值守”功能在 v5.3.0 已移除，v6.0.0 同样没有；现在所有按钮和快捷键都立即生效。
需要开机自动进入大屏时，可在 设置 → 通用 勾选“启动后自动进入有考试进行的考试大屏”。

**Q：显示端一直提示同步失败？**

先在同一网段用浏览器打开 `http://控制端IP:端口/api/health`，能返回 `{"ok": true}` 说明服务通；
再检查令牌、防火墙，以及控制端「允许网段」是否包含该 IP。

**Q：换了电脑后天气 Key 为空？**

DPAPI 绑定“本机 + 当前账户”，换机后无法解密属正常。程序会保留原密文，在设置里重新填写即可。

**Q：控制端改外观后，显示端会退回列表吗？**

不会。考试用 uid 匹配，外观变化不写数据库；只有控制端删除 / 改名考试且无法匹配时才会回到列表。

**Q：双击后没窗口，只弹 `Could not create temporary directory!`？**

单文件解包失败，通常是系统 `%TEMP%` 不可用。v5 已把解包目录改到 `%LOCALAPPDATA%\_MEIxxxx`；
若该目录也被管控，请改用 `-Mode onedir` 的文件夹版。

**Q：大屏上的字还是小 / 太大？**

默认按屏幕自动缩放（1080p=100%，4K≈200%）；可在 设置 → 大屏行为 → 大屏字号 调整，或指定输出屏幕。
列表页只受“字号缩放 70%–170%”影响，不会跟着 4K 一起放大。

**Q：开机自启动没生效？**

自启动项写入 HKCU `Run`（名称 `ExamDisplayScreen`），需要当前账户有写权限，杀毒软件也可能拦截。

---

## 安全与隐私

- 天气 Key / Host、集控令牌用 Windows DPAPI（当前用户）加密存储；日志不打印凭据。
- 勾选“下发天气 Key”时，凭据会以明文随 HTTP 快照发到同一局域网（默认关闭）；
  建议同时开启令牌与签名，或用“允许网段”限制来源。
- 集控快照包含考试安排（非密钥）；不要把端口暴露到公网，建议只在可信局域网使用。
- 分享源码或打包目录前，请勿包含 `config.json`、`exam_data.db`、`app.log`、`weather_cache.json` 等运行期文件。

---

## 许可证

本项目代码采用 [MIT License](LICENSE)。
打包产物包含 PySide6 / Qt（LGPLv3）与和风天气数据，详见 [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md)。

## 反馈与更新

- 仓库：https://github.com/YIGEZIJUE/ExamDisplayScreen
- Releases：https://github.com/YIGEZIJUE/ExamDisplayScreen/releases
- 更新日志：[CHANGELOG.md](CHANGELOG.md)（当前版本 v6.0.0）
- 问题 / 建议：欢迎开 Issue 或提交 PR；提交前请先跑 `ruff check .` 与全部离屏测试。
