"""版本与程序标识：全项目唯一的版本号来源。

打包脚本、窗口标题、关于对话框、集控协议、日志都从这里取值，
避免再出现“APP_VERSION=3.0、exe 叫 v4、协议里又是 3.0”的漂移。
"""

APP_NAME = "考试信息大屏展示系统"
APP_ID = "ExamDisplayScreen"
__version__ = "5.0.2"
__release_date__ = "2026-12-12"

# 集控快照协议版本：改结构时 +1，显示端据此拒绝/提示升级
SNAPSHOT_VERSION = 2

USER_AGENT = "ExamDisplay/%s" % __version__

# 发布后填写真实仓库地址；留空则关于对话框不显示链接
PROJECT_URL = "https://github.com/YIGEZIJUE/ExamDisplayScreen"
