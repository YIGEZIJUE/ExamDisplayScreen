# AGENTS.md — 给后续 DSH / 编码代理的项目说明

## 项目速览

PySide6 桌面程序：考试列表 + 大屏展示 + 局域网集控（控制端 / 显示端 / 在线看板）。
入口 `main.py`，核心层 `app/`（不依赖 Qt），界面层 `ui/`，测试 `tests/`。

## 常用命令

```powershell
pip install -r requirements.txt          # 运行依赖（PySide6-Essentials）
python main.py                           # 启动

# 测试：没有显示器时必须设 offscreen
$env:QT_QPA_PLATFORM = "offscreen"
python -m unittest discover -s tests -v

pip install -r requirements-dev.txt      # 打包 + ruff
ruff check .                             # 代码检查
powershell -File .\build.ps1             # 打包（产物默认在上一级目录）
```

## 目录职责

- `app/`：时间解析 / 场次状态 / 数据访问 / 配置 / 天气 / 集控协议。
  **不允许 import PySide6**，所有规则都应能单独单元测试。
- `app/schedule.py`：展示范围、摘要文案、进度条数据、科目卡片文案（纯函数，v6 起在这里加单测）。
- `ui/`：只做展示与交互；业务判断调用 `app/`。
  - `mainwindow.py` 是协调层：计时器、天气/集控后台任务、数据读取、页面切换与弹窗编排；
    不直接创建大屏/列表控件。
  - `exam_list_page.py`（`ExamListPage` + `ExamTable`）只发信号 + `populate(rows, total, selected_id)`；
  - `display_page.py`（`DisplayPage`）只接收 subjects / summary / progress / weather 纯数据并渲染；
  - `dialogs.py` 是 `ExamDialog`，`settings_dialog.py` 是 `SettingsDialog`；
  - `common.py::build_fonts` 统一生成字体，两个页面共用。
- `tests/`：`test_core.py`、`test_gui.py`、`test_v5.py`、`test_v6.py`；GUI 测试必须离屏可跑。

## 改动约定

- **改配置项**：`app/config.py::DEFAULT_UI/DEFAULT_CONFIG` → `ui/settings_dialog.py` 设置页 →
  `docs/config.md` + README 常用项 → 测试。配置只写默认结构里存在的键。
- **改数据库结构**：`app/db.py` 的 `_migrate_schema` 里加幂等迁移，并补一条“旧库升级”测试；
  不要直接删表重建。
- **改集控协议**：`app/control.py`；同时改 `SNAPSHOT_VERSION`、显示端兼容判断和测试。
- **改大屏布局**：`ui/display_page.py`；**改列表**：`ui/exam_list_page.py`；**改流程**：`ui/mainwindow.py`。
  注意 7×24 长跑，新增 QTimer 必须在 `closeEvent` 里停掉。
- 提交前必须：`ruff check .` + 全部测试通过。

## 产品约束（2026-12 用户明确要求）

- **不要重新加入无人值守**：锁屏、PIN、自动跟随、防息屏 / 防睡眠、`--unlock` 已全部移除。
- **界面必须保留「全屏 / 退出全屏」「退出」按钮**（列表页与大屏页都要有，全屏时文字变为「退出全屏」）；
  另外保留「设置」「← 返回考试列表」和集控相关按钮。
- 快捷键保留：`Esc` 返回、`F11` 全屏切换、`F12` 退出、`Ctrl+,` 设置、`Ctrl+N` 新建；一律即时生效。
- 旧的 `ui.kiosk` / `ui.pin_hash` / `ui.auto_follow` 配置键不再识别，保存时会被丢弃。
- **触屏模式默认开启**（`ui.touch_mode=true`）：QSS 放大按钮/输入框/复选框/滚动条，列表行高 ≥ 56px，
  列表用 QScroller 支持按住拖动滚动；不要破坏桌面鼠标的单击/双击/滚轮操作。
- **自动提权**：`app/elevation.py` 在启动时通过 `ShellExecuteW("runas")` 请求管理员并重新启动自己；
  UAC 被取消必须回落为当前权限继续运行，不可死循环或阻塞。测试/调试可用 `EXAM_DISPLAY_NO_ELEVATE=1`。
- **大屏全屏时顶部栏必须保持可见**（返回列表 / 全屏 / 退出），触屏用户没有键盘也能操作。
- **保留 v6 的交互保护**：空状态引导、右键菜单、操作后自动选中、删除后 `Ctrl+Z` 撤销、
  考试编辑未保存确认、校验失败定位行、设置页的地址/令牌校验；不要为了“简洁”静默移除它们。

## 已知坑

- `QTableWidget.itemChanged` 会被 `setText` 再次触发，必须用 `_loading` 防重入。
- 配置可能是带 BOM 的 UTF-8；写配置必须“临时文件 + os.replace”原子替换。
- 天气密钥、集控令牌用 Windows DPAPI 加密，绑定机器/账户；换机无法解密时**保留原密文**，
  只有用户显式清空才删除。
- `PRAGMA journal_mode=WAL` 会返回一行，必须 fetch 掉再 commit。
- 单文件打包的解包目录在 `%LOCALAPPDATA%\_MEIxxxx`（父目录必须已存在；启动时清理带
  `.exam_display_runtime` 标记的残留，v4 的 `%LOCALAPPDATA%\ExamDisplayScreen\runtime` 也会清一次）。
- 大屏字号 = 屏幕倍率 × 用户 `font_scale`；列表页不跟着屏幕倍率放大。
- 远程命令带序号，已执行序号保存在 `control.last_command_seq`，避免重启后重复 reload。

## 发布流程

1. 改 `app/version.py` 的 `__version__`（唯一版本来源）与 `CHANGELOG.md`。
2. `ruff check .` + 全量测试。
3. 更新 `README.md` / `docs/论坛分享帖.md` 的功能与用例数。
4. `powershell -File .\build.ps1`；把 exe/文件夹版、`README.md`、`LICENSE`、`THIRD_PARTY_NOTICES.md` 一起发布。
5. `git tag vX.Y.Z` 并推送。
