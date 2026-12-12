# 考试信息大屏展示系统（ExamDisplayScreen）

[![CI](https://github.com/YIGEZIJUE/ExamDisplayScreen/actions/workflows/ci.yml/badge.svg)](https://github.com/YIGEZIJUE/ExamDisplayScreen/actions/workflows/ci.yml)

面向考场 / 教务场景的 Windows 桌面程序：集中管理考试日程，在大屏上以
“数字时钟 + 实时天气 + 考试科目列表”的形式展示安排，正在进行的科目自动高亮。
支持**局域网集控**（一台电脑统一给多块大屏下发配置与考试数据）、**无人值守锁屏**、
**在线大屏看板**与**界面自定义**。

![大屏预览](docs/preview_dark.png)

> 更多外观：`docs/preview_light.png`（浅色）、`docs/preview_green.png`（护眼）。

---

## v5 更新亮点

- **集控同步不再丢屏**：考试用稳定 `uid` 标识，控制端改主题 / 改名字后显示端仍停在大屏；
  只改外观时不写数据库。
- **真正能无人值守**：锁屏模式（隐藏按钮、拦截 Esc / F12 / Alt+F4、PIN 退出）、防息屏 / 防睡眠、
  自动跟随场次（一场考完自动切下一场）。
- **大屏自适应**：按输出屏幕尺寸计算字号（1080p = 1.0，4K ≈ 2.0），可手动指定；
  支持多显示器选择、当前场次进度条、滚动公告、跨天科目“次日”标注。
- **在线大屏看板**：控制端能看到每块屏的名称 / IP / 版本 / 当前考试 / 最后心跳，
  可远程“立即刷新 / 重载所有大屏 / 切到指定考试”。
- **协议 v2**：快照分 `exams_hash` / `ui_hash`，可选 HMAC 签名、允许网段；
  令牌与天气密钥都用 Windows DPAPI 加密。
- **数据与容错**：天气断网显示上次缓存、LocationID 随地区失效、重名考试友好提示、
  控制端端口被占用时明确报错、写库失败不再记“已同步”。
- **工程化**：版本号单一来源、应用图标 / Windows 版本资源、MIT LICENSE、
  GitHub Actions CI、`AGENTS.md`、74 项离屏测试。

完整背景与逐条改进说明见 [docs/改进建议.md](docs/改进建议.md)。

---

## 功能

### 考试管理
- 新建 / 修改 / 复制 / 删除考试，一场考试可含多个科目（名称、日期、起止时间、考场、备注）。
- **表格直接编辑**：双击单元格即可改日期 / 科目 / 时间 / 考场 / 备注，非法值会标红并在保存时定位到该行。
- **快速录入**：表单回车添加，日期与时间自动沿用上一条。
- **批量粘贴**：多行文本一次导入；`语文、数学、英语 2026-06-07 09:00-11:30 第3考场` 可一次建多科。
- **从剪贴板导入**：把 Excel / 微信里复制的多行内容直接粘进来。
- **复制选中行**（Ctrl+D）、**删除选中行**（Del，支持多选）、列表实时统计科目数、总时长与跨天科目数。
- 列表支持按考试名称 / 科目 / 考场筛选，双击直接进入大屏。
- 重名考试会提示“名称已存在”，不再弹数据库英文异常。

### 大屏展示
- 数字时钟（对齐整秒刷新，可用 12/24 小时制、可关闭秒）、日期、天气、科目列表。
- 科目按「日期 → 开始时间」排序，进行中的科目高亮并显示“● 考试中”，已结束置灰。
- 跨天科目（如 22:00-02:00）状态与**剩余时间**都正确，列表里显示“次日 02:00”。
- 顶部摘要：当前科目 + 剩余时间；休息时段显示下一场与倒计时；全部结束显示结束语。
- 当前场次进度条、滚动公告、考场 / 备注随科目显示。
- 展示范围可选：全部科目 / 今天 + 每日重复 / 当前场次 + 下一场。
- 字号按屏幕自动缩放（也可手动 80%–200%），支持指定输出到哪块显示器。
- 天气失败时显示上次成功的缓存数据，不把“未配置 API Key”之类的配置错误投到大屏上。

### 无人值守
- **锁屏模式**：进入大屏后隐藏全部按钮和鼠标指针，拦截 `Esc` / `F12` / `Ctrl+,` / `Alt+F4`，
  退出需要 4–8 位 PIN。
- **防息屏**：展示期间调用 Windows `SetThreadExecutionState`，系统不会自动关屏 / 睡眠。
- **自动跟随**：每秒检查日程，一场考完自动切到下一场；多个考场同时考试时不会来回抢屏。
- 开机自启、单实例、日志轮转、异常兜底。
- 忘记 PIN：`ExamDisplayScreen.exe --unlock`（或删除 `config.json` 里的 `ui.pin_hash`）。

### 界面自定义
- 主题：深色 / 浅色 / 护眼；主色可从预设中选择或直接填 `#RRGGBB`。
- 字号缩放 70%–170%（列表页），大屏额外叠加屏幕倍率。
- 模块显隐：时钟、日期、天气、科目列表可分别关闭。
- 时钟格式：24/12 小时制、是否显示秒。
- 大屏顶部标题（如学校名称）与滚动公告。

### 集控（局域网统一下发）
- 三种模式：独立运行 / **控制端**（本机起 HTTP 服务下发）/ **显示端**（定时拉取并应用）。
- 下发内容：大屏外观配置、天气地区、全部考试数据、公告；可选是否连天气 Key/Host 一起下发。
- 内容分 `exams_hash` / `ui_hash`，**只改外观不写数据库**，考试 id / uid 保持稳定。
- 可选令牌（`X-Token`，DPAPI 加密存储）、HMAC 签名、允许网段限制。
- **在线大屏看板**：显示端每次同步上报名称 / 版本 / 当前考试 / 最后错误，
  控制端可查看在线状态，并下发“立即刷新 / 重载 / 切到指定考试”。
- 显示端同步失败按 10s → 20s → 40s → 80s → 300s 退避重试，主界面右上角显示状态。
- 控制端改端口 / 令牌 / 网段后自动重启服务，不会继续用旧配置监听。

### 其他
- 配置与数据 SQLite 持久化；敏感字段（天气 Key/Host、集控令牌）用 Windows DPAPI 加密存储。
- 天气 LocationID 按地区缓存、更换地区自动重新解析；最近一次成功天气落盘。
- 数据目录优先程序目录，不可写时自动退到 `%LOCALAPPDATA%\ExamDisplayScreen`。
- 大屏动画克制（淡入 / 状态闪烁），长时间运行稳定。

---

## 目录结构

```
ExamDisplayScreen/
├─ main.py               # 入口（DPI、日志、单实例、--unlock、启动窗口）
├─ app/                  # 与界面无关的核心层
│   ├─ version.py        # 唯一的版本号 / 协议版本来源
│   ├─ paths.py          # 数据目录、资源路径、解包残留清理
│   ├─ util.py           # 配置值容错转换
│   ├─ timeutil.py       # 时间/日期解析、场次时间窗、状态、排序、时钟格式
│   ├─ schedule.py       # 展示范围裁剪、自动跟随选场次
│   ├─ config.py         # 配置读写 + DPAPI 加密 + 默认值合并
│   ├─ db.py             # SQLite、schema 迁移、uid、导出/整体替换
│   ├─ weather.py        # 和风天气客户端 + 地区缓存 + 离线缓存
│   ├─ control.py        # 集控：快照 v2 + HTTP 服务 + 拉取 + 看板 + 远程命令
│   ├─ lock.py           # 锁屏 PIN 的 PBKDF2 哈希
│   ├─ power.py          # 防息屏 / 防睡眠
│   └─ autostart.py      # 开机自启动
├─ ui/                   # 界面层
│   ├─ theme.py          # 三套配色 + 主色 + 字号 → 生成 QSS
│   ├─ common.py         # 字体、按钮、动画、滚动公告、屏幕倍率
│   ├─ mainwindow.py     # 主窗口（列表 / 大屏 / 锁屏 / 自动跟随 / 集控）
│   ├─ dialogs.py        # 考试编辑、设置（五页签）、PIN
│   ├─ clients.py        # 在线大屏看板
│   └─ about.py          # 关于 / 版本 / 数据目录 / 许可
├─ tests/                # 单元 + 界面测试（离屏）
├─ tools/                # 图标、版本资源生成脚本
├─ assets/               # app.ico / app.png
├─ docs/                 # 预览图、改进建议、论坛帖
├─ archive/              # 旧版单文件实现（仅存档）
├─ .github/workflows/    # CI
├─ build.ps1             # 一键打包（图标 / 版本资源 / 测试）
├─ AGENTS.md             # 给后续 DSH / 编码代理的项目说明
├─ LICENSE               # MIT
├─ THIRD_PARTY_NOTICES.md
├─ pyproject.toml        # ruff 配置
├─ requirements.txt / requirements-dev.txt
└─ CHANGELOG.md
```

运行期文件（与 exe 或 `main.py` 同目录；目录不可写时改存 `%LOCALAPPDATA%\ExamDisplayScreen`）：

| 文件 | 说明 |
| --- | --- |
| `config.json` | 配置（含 `ui` / `control` 分组，敏感字段为 `enc$v1$` 密文） |
| `exam_data.db` | SQLite 数据库（WAL 模式，schema v2） |
| `weather_cache.json` | 最近一次成功的天气数据（断网兜底） |
| `app.log` | 运行日志（轮转，最多 2×512KB） |

---

## 运行与打包

要求：Windows 10 / 11 64 位、Python 3.10+（开发环境用 3.11）。

```bash
pip install -r requirements.txt        # 只需要 PySide6-Essentials
python main.py
```

测试：

```bash
# 没有显示器时必须指定离屏
$env:QT_QPA_PLATFORM = "offscreen"     # PowerShell
python -m unittest discover -s tests -v
ruff check .
```

打包（产物默认输出到项目上一级目录，避免覆盖旧的 exe）：

```powershell
pip install -r requirements-dev.txt
powershell -ExecutionPolicy Bypass -File .\build.ps1
# 指定名字/输出目录
powershell -File .\build.ps1 -Name ExamDisplayScreen_v5 -Dist D:\开学大礼包
# 免解包的文件夹版（受限电脑用，整目录拷贝即可）
powershell -File .\build.ps1 -Mode onedir
```

打包脚本会自动：读取 `app/version.py` 的版本号 → 生成 Windows 版本资源 → 带图标打包 →
运行全部离屏测试。产物名称默认 `ExamDisplayScreen_v5.exe`。

**为什么要指定解包目录（`--runtime-tmpdir`）**

单文件 exe 启动时会先把内部文件解包到一个临时目录。默认用系统 `%TEMP%`，
但部分学校电脑的普通账户没有可用的 TEMP（被管控、重定向或不可写），
启动时就会弹 `Could not create temporary directory!`（中文环境显示“无法创建临时文件”）。

因此单文件版默认把解包目录改到用户目录（`%LOCALAPPDATA%` 一定存在；
PyInstaller 不会递归创建父目录，所以不能直接写 `%LOCALAPPDATA%\ExamDisplayScreen\runtime`）：

```
--runtime-tmpdir "%LOCALAPPDATA%"
```

解包目录是 `%LOCALAPPDATA%\_MEIxxxx`（每个约 90MB）。程序启动时会给当前目录写一个
`.exam_display_runtime` 标记，并在启动时清理上次异常退出残留的、带同一标记的 `_MEI*` 目录；
不会误删其它 PyInstaller 程序的解包目录。v4 旧路径 `%LOCALAPPDATA%\ExamDisplayScreen\runtime`
里的残留也会一并清理一次。

如果连用户目录也不允许写入/执行，请改用 `-Mode onedir` 的文件夹版：
它不解包、不写临时目录，双击目录里的 exe 即可运行。

---

## 快捷键

| 快捷键 | 功能 |
| --- | --- |
| `F11` | 全屏 / 退出全屏 |
| `Esc` | 大屏返回列表（锁屏时需要 PIN；不在大屏时退出全屏） |
| `F12` | 退出程序（锁屏时需要 PIN） |
| `Ctrl+,` | 打开设置（锁屏时需要 PIN） |
| `Ctrl+N` | 新建考试（锁屏时需要 PIN） |
| `Enter` | 列表中进入所选考试大屏；录入表单中添加到列表 |
| `Del` / `Ctrl+D` | 编辑表格中删除 / 复制选中行 |
| `--unlock` | 启动参数：关闭锁屏并清空 PIN（救援） |

---

## 锁屏 / 无人值守

在 设置 → 大屏行为：

1. 勾选“进入大屏后锁屏”；
2. 设置 4–8 位数字 PIN（只存 PBKDF2 哈希）；
3. 建议同时勾选“自动跟随”；防息屏无需设置，进入大屏自动生效。

锁屏后：大屏不再显示“返回 / 全屏 / 退出”按钮，鼠标指针隐藏，`Esc` / `F12` / `Alt+F4`
都会先要求 PIN。需要更强隔离时可配合 Windows 的“展台模式 / 分配访问”（Assigned Access）。

**忘记 PIN**：运行 `ExamDisplayScreen.exe --unlock`，或在程序目录删除 `config.json` 里的
`ui.pin_hash` 并勾掉 `ui.kiosk`。PIN 哈希不依赖网络，重置不会影响考试数据。

---

## 集控部署步骤

1. **控制端**（通常是教务电脑）：
   - 打开 设置 → 集控 → 模式选「控制端」，设端口（默认 8765），建议设一个令牌；
   - 可选：填写“允许网段”（如 `192.168.1.0/24`），并保持“签名”开启；
   - 保存后服务立即启动；改端口/令牌/网段会自动重启服务；
   - **首次以控制端运行会弹出 Windows 防火墙授权，请勾选“专用网络”并允许**，否则显示端连不上。
2. **显示端**（每块大屏）：
   - 设置 → 集控 → 模式选「显示端」，填控制端地址（如 `192.168.1.10:8765`）和同一令牌；
   - 同步间隔默认 60 秒；保存后立即同步一次，之后按间隔自动拉取；
   - 可点「立即测试连接」先验证是否连通（后台线程，不卡界面）。
3. **在线看板**：控制端主界面点「在线大屏」，可以看到名称 / IP / 版本 / 当前考试 / 心跳，
   并下发“立即刷新”“重载所有大屏”“切到指定考试”。

注意：

- 显示端本地的手工修改会被下一次下发覆盖，显示端建议只用来展示；
- 不设令牌时同网段任何人都能读取（内容含考试安排，不含密钥除非勾选“下发天气 Key”）；
- 跨网段 / 防火墙拦截时，需要在控制端放行该端口（Windows 防火墙“允许应用”）。

---

## 配置说明（`config.json`）

| 字段 | 默认 | 说明 |
| --- | --- | --- |
| `weather_key` / `weather_host` | `""` | 和风天气凭据（DPAPI 加密存储） |
| `weather_location` | `北京` | 城市名或 LocationID |
| `fullscreen` | `true` | 启动全屏 |
| `auto_enter_display` | `false` | 启动后自动进入有考试进行的考试大屏 |
| `window_width` / `window_height` | `1280` / `800` | 非全屏窗口尺寸 |
| `ui.theme` | `dark` | `dark` / `light` / `green` |
| `ui.accent` | `""` | 主色，空=跟随主题 |
| `ui.font_scale` | `1.0` | 0.7–1.7 |
| `ui.show_clock` / `show_date` / `show_weather` / `show_subjects` | `true` | 模块显隐 |
| `ui.clock_24h` / `ui.show_seconds` | `true` | 时钟格式 |
| `ui.banner` | `""` | 大屏顶部标题 |
| `ui.notice` | `""` | 滚动公告（空=不显示） |
| `ui.kiosk` | `false` | 锁屏模式 |
| `ui.pin_hash` | `""` | 退出 PIN 的 PBKDF2 哈希（不是明文） |
| `ui.auto_follow` | `true` | 自动跟随进行中的场次 |
| `ui.screen` | `""` | 输出屏幕名称；空=主屏 |
| `ui.display_scale` | `auto` | `auto` / `0.8` / `1.0` / `1.25` / `1.5` / `2.0` |
| `ui.display_mode` | `all` | `all` / `today` / `next` |
| `ui.progress_bar` | `true` | 当前场次进度条 |
| `control.mode` | `standalone` | `standalone` / `server` / `client` |
| `control.server_port` | `8765` | 控制端监听端口 |
| `control.token` | `""` | 集控令牌（DPAPI 加密存储） |
| `control.share_weather` | `false` | 下发时是否含天气 Key/Host |
| `control.client_url` | `""` | 显示端填写控制端地址 |
| `control.interval` | `60` | 显示端同步间隔（秒） |
| `control.allow_ips` | `""` | 控制端允许网段，逗号/换行分隔 |
| `control.signature` | `true` | 对下发内容做 HMAC 签名 |
| `control.device_id` | 自动生成 | 本机唯一标识（看板用） |
| `control.client_name` | `""` | 显示端名称，空=计算机名 |
| `control.last_command_seq` | `0` | 已执行远程命令序号（防止重启重复执行） |

配置支持带 BOM 的文件；未知字段不会被写入；敏感字段在换机无法解密时会保留原密文，
只有用户显式清空才会删除。

---

## 测试

```bash
$env:QT_QPA_PLATFORM = "offscreen"
python -m unittest discover -s tests -v
```

- `tests/test_core.py`：时间/日期解析、状态、排序、配置、数据库迁移、集控快照、主题 QSS。
- `tests/test_gui.py`：离屏窗口、编辑对话框、主题、模块显隐、锁屏、字号、集控服务、显示端同步。
- `tests/test_v5.py`：跨天剩余时间、uid 同步、密文保留、集控 v2、在线看板、天气缓存、
  PIN 哈希、自动跟随。

共 74 项用例，不需要真实显示器，可在 GitHub Actions 的 windows-latest 上跑。

---

## 常见问题

**Q：显示端一直提示同步失败？**
先在同一网段用浏览器打开 `http://控制端IP:端口/api/health`，能返回 `{"ok": true}` 说明服务通；
再检查令牌是否一致、是否被防火墙拦截、控制端“允许网段”是否包含该 IP。

**Q：控制端改外观后，大屏会退回列表吗？**
v5 起不会。考试用 uid 匹配，外观变化不写数据库；只有控制端把该考试删掉/改名且无法匹配时才会回列表。

**Q：换了电脑后天气 Key 为空？**
DPAPI 绑定“本机 + 当前账户”，换机后无法解密属正常。程序会**保留原密文**不清空，
在设置里重新填写一次即可。

**Q：显示端被同步覆盖了怎么办？**
集控是“整体替换”策略；要保留本地数据请把该机改回「独立运行」，或在控制端维护数据。

**Q：开机自启动没生效？**
自启动项写入 HKCU `Run`（名称 `ExamDisplayScreen`），需当前账户有写权限，杀毒软件也可能拦截。

**Q：双击后没窗口，只弹 `Could not create temporary directory!`（无法创建临时文件）？**
这是单文件 exe 解包失败，不是程序本身的错：普通账户没有可用的系统 `%TEMP%`。
v5 起解包目录改到 `%LOCALAPPDATA%\_MEIxxxx`（父目录一定存在），并在启动时清理带标记的残留；
如果连 `%LOCALAPPDATA%` 也不允许写/执行，改用免解包的**文件夹版**：解压后直接运行目录里的 exe。

**Q：大屏上的字还是小 / 太大？**
v5 默认按屏幕自动缩放（1080p=100%，4K≈200%）；可在 设置 → 大屏行为 → 大屏字号 里改，
或指定输出屏幕。列表页只受“字号缩放 70%–170%”影响，不会跟着 4K 一起放大。

**Q：普通账户能正常用吗？**
可以。程序只在用户自己的目录里写数据：程序目录可写就写程序目录，
不可写（如装在 `C:\Program Files`）会自动改存 `%LOCALAPPDATA%\ExamDisplayScreen`。
不需要管理员权限；只有「控制端」首次监听端口时会弹一次 Windows 防火墙授权，
需要管理员点“允许”，否则显示端连不上（显示端本身不需要）。

---

## 安全与隐私

- 天气 Key / Host、集控令牌用 Windows DPAPI（当前用户）加密存储；日志不打印凭据。
- 勾选“下发天气 Key”时，凭据会以明文随 HTTP 快照发到同一局域网，默认关闭；
  建议同时开启令牌与签名，或用“允许网段”限制来源。
- 集控快照包含考试安排（非密钥）；对公网暴露端口不安全，建议只在可信局域网使用。
- 锁屏 PIN 只存 PBKDF2 哈希；`--unlock` 是本地救援手段，能物理接触电脑的人仍可解除锁屏。

---

## 许可证

本项目代码采用 [MIT License](LICENSE)。
打包产物包含 PySide6 / Qt（LGPLv3）与和风天气数据，详见 [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md)。

## 反馈

- GitHub 仓库：https://github.com/YIGEZIJUE/ExamDisplayScreen
- 问题 / 建议：欢迎开 Issue 或直接改代码提 PR；提交前请先跑
  `ruff check .` 与全部离屏测试。

---

## 免责声明

本项目用于考试信息展示。请妥善保管 `config.json`（内含天气 API 凭据与集控令牌），
集控功能仅建议在可信局域网内使用。
