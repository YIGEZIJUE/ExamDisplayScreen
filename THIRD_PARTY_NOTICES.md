# 第三方组件与数据来源

本项目源码采用 [MIT License](LICENSE)。打包后的程序还包含以下第三方组件，
分发时请一并保留本文件与相应许可证文本。

## PySide6 / Qt

- 项目：https://www.qt.io/qt-for-python
- 许可证：LGPLv3（另有商业许可可选）
- 说明：程序动态链接 PySide6 / Qt 库；打包产物中已包含所需 DLL。
  如需替换 Qt 版本，可从 PySide6 官方 wheel 中替换对应库文件。
  LGPLv3 全文见 https://www.gnu.org/licenses/lgpl-3.0.html

## 和风天气 QWeather

- 项目：https://www.qweather.com
- 用途：实时天气与空气质量数据；需要用户自行申请 API Key。
- 说明：天气数据版权归和风天气所有，界面中已标注数据来源。
  使用条款见 https://www.qweather.com/terms

## PyInstaller

- 项目：https://pyinstaller.org
- 许可证：GPLv2 + Bootloader exception
- 说明：仅用于生成 Windows 可执行文件，其 Bootloader exception 允许分发打包后的程序。

## Python

- 项目：https://www.python.org
- 许可证：PSF License
