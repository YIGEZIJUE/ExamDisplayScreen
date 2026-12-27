# 配置说明（`config.json`）

配置文件默认位于 exe / `main.py` 同目录；该目录不可写时位于 `%LOCALAPPDATA%\ExamDisplayScreen\config.json`。
按 `ui` / `control` 分组，支持带 BOM 的 UTF-8；未知字段和已移除的旧字段不会被写入。
敏感字段（`weather_key`、`weather_host`、`control.token`）以 `enc$v1$` 密文保存；
换机后无法解密的密文会原样保留，只有在设置里显式清空才会删除。

## 顶层

| 字段 | 默认 | 说明 |
| --- | --- | --- |
| `weather_key` | `""` | 和风天气 API Key（DPAPI 加密存储） |
| `weather_host` | `""` | 和风天气 API Host（DPAPI 加密存储） |
| `weather_location` | `北京` | 城市名或 LocationID |
| `fullscreen` | `true` | 启动后全屏 |
| `auto_enter_display` | `false` | 启动后自动进入有考试进行的大屏 |
| `window_width` / `window_height` | `1280` / `800` | 非全屏窗口尺寸 |

## `ui`

| 字段 | 默认 | 说明 |
| --- | --- | --- |
| `theme` | `dark` | `dark` / `light` / `green` |
| `accent` | `""` | 主色 `#RRGGBB`，空 = 跟随主题 |
| `font_scale` | `1.0` | 全局字号缩放，0.7–1.7 |
| `show_clock` / `show_date` / `show_weather` / `show_subjects` | `true` | 大屏模块显隐 |
| `clock_24h` / `show_seconds` | `true` | 时钟格式 |
| `banner` | `""` | 大屏顶部标题（如学校名），留空则不显示 |
| `notice` | `""` | 滚动公告，留空不显示 |
| `screen` | `""` | 输出屏幕名称；空 = 主屏 |
| `display_scale` | `auto` | 大屏字号倍率：`auto` / `0.8` / `1.0` / `1.25` / `1.5` / `2.0` |
| `display_mode` | `all` | 展示范围：`all` 全部 / `today` 今天+每日重复 / `next` 当前+下一场 |
| `touch_mode` | `true` | 触屏模式：大按钮、大行高（≥56 px）、列表可拖动滚动 |
| `progress_bar` | `true` | 当前场次剩余时间进度条 |

> 旧版本的 `ui.kiosk`、`ui.pin_hash`、`ui.auto_follow` 已随无人值守功能在 v5.3.0 移除；
> 配置里即使还有这些字段也会被忽略，并在下次保存时丢弃。

## `control`

| 字段 | 默认 | 说明 |
| --- | --- | --- |
| `mode` | `standalone` | `standalone` 独立 / `server` 控制端 / `client` 显示端 |
| `server_port` | `8765` | 控制端监听端口 |
| `token` | `""` | 集控令牌（DPAPI 加密存储） |
| `share_weather` | `false` | 下发时是否包含天气 Key / Host |
| `client_url` | `""` | 显示端填写的控制端地址，如 `192.168.1.10:8765` |
| `interval` | `60` | 显示端同步间隔（秒） |
| `allow_ips` | `""` | 控制端允许的网段，逗号 / 换行分隔，如 `192.168.1.0/24`；空 = 不限 |
| `signature` | `true` | 控制端对下发内容做 HMAC-SHA256 签名 |
| `device_id` | 自动生成 | 本机唯一标识（看板用） |
| `client_name` | `""` | 显示端名称；空 = 计算机名 |
| `last_hash` / `last_exams_hash` | `""` | 最近一次成功应用的快照哈希（写库成功后才更新） |
| `last_sync` | `""` | 最近一次成功同步时间 |
| `last_command_seq` | `0` | 已执行的远程命令序号（防止重启后重复执行 reload） |

## 相关环境变量

| 变量 | 说明 |
| --- | --- |
| `EXAM_DISPLAY_NO_ELEVATE=1` | 跳过启动时的管理员提权（调试 / 不想弹 UAC 时使用） |

## 数据文件

| 文件 | 说明 |
| --- | --- |
| `config.json` | 本配置 |
| `exam_data.db` | SQLite 数据库（WAL，schema v2），保存考试 / 科目 / uid / 表格迁移信息 |
| `weather_cache.json` | 最近一次成功的天气数据（断网兜底），不保存 API Key |
| `app.log` | 运行日志（轮转，最多 2×512 KB） |
| `backups/` | 预留的备份目录 |

以上运行期文件都在 `.gitignore` 中，不会被提交到仓库。
