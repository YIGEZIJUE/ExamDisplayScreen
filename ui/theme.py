"""主题与样式：三套配色 + 自定义主色 + 字号缩放，统一生成 QSS。"""

THEMES = {
    "dark": {
        "label": "深色",
        "bg": "#0a1628",
        "bg_soft": "#14263f",
        "bg_card": "#10203a",
        "fg": "#eef4ff",
        "fg_dim": "#9db1cc",
        "accent": "#22c8ff",
        "hot": "#ffb648",
        "hot_bg": "#3a2c10",
        "hot_fg": "#ffffff",
        "ok": "#5fe0a8",
        "err": "#ff5f6d",
        "border": "#1e3a5f",
        "hover": "#1c3658",
        "pressed": "#162c48",
        "input_bg": "#14263f",
    },
    "light": {
        "label": "浅色",
        "bg": "#eef2f8",
        "bg_soft": "#ffffff",
        "bg_card": "#ffffff",
        "fg": "#17233a",
        "fg_dim": "#5d6f8a",
        "accent": "#1f7ae0",
        "hot": "#b45f00",
        "hot_bg": "#fff0d6",
        "hot_fg": "#7a3a00",
        "ok": "#0a8f5b",
        "err": "#d0342c",
        "border": "#d7e0ec",
        "hover": "#e8f0fb",
        "pressed": "#dbe7f7",
        "input_bg": "#ffffff",
    },
    "green": {
        "label": "护眼",
        "bg": "#0e2018",
        "bg_soft": "#17362a",
        "bg_card": "#143026",
        "fg": "#e9f6ee",
        "fg_dim": "#9cc0aa",
        "accent": "#5ce1a0",
        "hot": "#ffc857",
        "hot_bg": "#33300f",
        "hot_fg": "#ffe7b0",
        "ok": "#7ee2b0",
        "err": "#ff7b72",
        "border": "#245442",
        "hover": "#1d4433",
        "pressed": "#17392b",
        "input_bg": "#17362a",
    },
}

ACCENTS = {
    "青蓝": "#22c8ff",
    "天蓝": "#4c9aff",
    "翠绿": "#39d98a",
    "橙金": "#ffb648",
    "玫红": "#ff6b9a",
    "紫色": "#a78bfa",
}

THEME_ORDER = ("dark", "light", "green")


def _luminance(hex_color):
    try:
        h = hex_color.lstrip("#")
        r, g, b = (int(h[i:i + 2], 16) for i in (0, 2, 4))
    except (ValueError, IndexError):
        return 0.5
    return (0.299 * r + 0.587 * g + 0.114 * b) / 255.0


def contrast_text(hex_color):
    """在主色背景上选可读的前景色。"""
    return "#04121f" if _luminance(hex_color) > 0.6 else "#ffffff"


def palette(theme="dark", accent=""):
    base = dict(THEMES.get(theme) or THEMES["dark"])
    if accent:
        base["accent"] = accent
    base["accent_fg"] = contrast_text(base["accent"])
    base["theme"] = theme if theme in THEMES else "dark"
    return base


def build_stylesheet(p, scale=1.0, family="Microsoft YaHei UI", touch=False):
    """生成整套 QSS；scale 控制字号缩放，touch 放大按钮 / 输入框 / 行高与滚动条等触屏目标。"""
    def fs(pt):
        return max(8, int(round(pt * scale)))

    bg = p["bg"]
    bg_soft = p["bg_soft"]
    bg_card = p["bg_card"]
    fg = p["fg"]
    fg_dim = p["fg_dim"]
    accent = p["accent"]
    accent_fg = p["accent_fg"]
    hot = p["hot"]
    hot_bg = p["hot_bg"]
    hot_fg = p.get("hot_fg", "#ffffff")
    err = p["err"]
    border = p["border"]
    hover = p["hover"]
    pressed = p["pressed"]
    input_bg = p["input_bg"]

    qss = f"""
* {{ font-family: "{family}"; }}
QMainWindow, QDialog {{ background-color: {bg}; }}
QStackedWidget#pageStack {{ background-color: {bg}; }}
QWidget {{ color: {fg}; background: transparent; }}
QStatusBar {{ background: transparent; color: {fg_dim}; font-size: {fs(10)}pt; }}
QStatusBar::item {{ border: none; }}
QMenu {{ background-color: {bg_card}; color: {fg}; border: 1px solid {border}; padding: 6px; }}
QMenu::item {{ padding: 6px 24px; border-radius: 6px; }}
QMenu::item:selected {{ background-color: {hover}; }}
QFrame#card {{ background-color: {bg_card}; border: none; border-radius: 16px; }}
QFrame#subjectRow {{ background-color: {bg_card}; border: 1px solid transparent; border-radius: 12px; }}
QFrame#subjectRow[running="true"] {{ background-color: {hot_bg}; border: 1px solid {hot}; }}
QLabel {{ background: transparent; }}
QLabel#subjectName {{ color: {fg}; }}
QLabel#subjectName[running="true"] {{ color: {hot_fg}; }}
QLabel#subjectName[finished="true"] {{ color: {fg_dim}; }}
QLabel#subjectTime {{ color: {fg_dim}; }}
QLabel#subjectTime[running="true"] {{ color: {hot}; }}
QLabel#subjectStatus {{ color: {fg_dim}; }}
QLabel#subjectStatus[running="true"] {{ color: {hot}; }}
QLabel#subjectStatus[finished="true"] {{ color: {fg_dim}; }}
QFrame#notice {{ background-color: {bg_card}; border: 1px solid {border}; border-radius: 10px; }}
QProgressBar {{
    background-color: {bg_soft}; border: none; border-radius: 5px;
    height: 10px; text-align: center; color: {fg_dim}; font-size: {fs(9)}pt;
}}
QProgressBar::chunk {{ background-color: {hot}; border-radius: 5px; }}
QLabel#chip {{ background-color: {bg_soft}; color: {fg_dim}; border-radius: 9px; padding: 2px 10px; }}
QPushButton {{
    background-color: {bg_soft}; color: {fg}; border: none; border-radius: 10px;
    padding: 8px 20px; font-size: {fs(12)}pt;
}}
QPushButton:hover {{ background-color: {hover}; }}
QPushButton:pressed {{ background-color: {pressed}; }}
QPushButton:disabled {{ color: {fg_dim}; }}
QPushButton#accent {{ background-color: {accent}; color: {accent_fg}; font-weight: bold; }}
QPushButton#accent:hover {{ background-color: {accent}; }}
QPushButton#danger {{ background-color: {err}; color: #ffffff; }}
QPushButton#danger:hover {{ background-color: {err}; }}
QPushButton#ghost {{ background-color: transparent; border: 1px solid {border}; }}
QLineEdit, QSpinBox, QComboBox {{
    background-color: {input_bg}; color: {fg}; border: 1px solid {border}; border-radius: 8px;
    padding: 7px 10px; font-size: {fs(11)}pt;
    selection-background-color: {accent}; selection-color: {accent_fg};
}}
QLineEdit:focus, QSpinBox:focus, QComboBox:focus {{ border: 1px solid {accent}; }}
QComboBox QAbstractItemView {{
    background-color: {bg_card}; color: {fg}; border: 1px solid {border};
    selection-background-color: {accent}; selection-color: {accent_fg};
}}
QPlainTextEdit {{
    background-color: {input_bg}; color: {fg}; border: 1px solid {border};
    border-radius: 8px; padding: 6px; font-size: {fs(10)}pt;
    selection-background-color: {accent}; selection-color: {accent_fg};
}}
QPlainTextEdit:focus {{ border: 1px solid {accent}; }}
QTableWidget {{
    background-color: {bg_soft}; border: none; border-radius: 10px;
    gridline-color: transparent; outline: none; font-size: {fs(11)}pt;
    alternate-background-color: {bg_card};
}}
QTableWidget::item {{ padding: 6px; border: none; }}
QTableWidget::item:selected {{ background-color: {accent}; color: {accent_fg}; }}
QTableWidget#editTable::item {{ padding: 0px 6px; border: none; }}
QAbstractItemView QLineEdit {{
    padding: 0px 4px; border: 1px solid {accent}; border-radius: 3px;
    background-color: {input_bg}; color: {fg};
    selection-background-color: {accent}; selection-color: {accent_fg};
}}
QHeaderView::section {{
    background-color: {bg_card}; color: {accent}; border: none;
    padding: 8px; font-weight: bold; font-size: {fs(11)}pt;
}}
QScrollBar:vertical {{ background: transparent; width: 10px; margin: 0; }}
QScrollBar::handle:vertical {{ background: {border}; border-radius: 5px; min-height: 30px; }}
QScrollBar::handle:vertical:hover {{ background: {fg_dim}; }}
QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical {{ height: 0; }}
QScrollBar:horizontal {{ background: transparent; height: 10px; margin: 0; }}
QScrollBar::handle:horizontal {{ background: {border}; border-radius: 5px; min-width: 30px; }}
QScrollBar::add-line:horizontal, QScrollBar::sub-line:horizontal {{ width: 0; }}
QCheckBox, QRadioButton {{ color: {fg}; spacing: 8px; font-size: {fs(12)}pt; }}
QCheckBox::indicator {{ width: 18px; height: 18px; border-radius: 4px;
    border: 1px solid {border}; background-color: {bg_soft}; }}
QCheckBox::indicator:checked {{ background-color: {accent}; border-color: {accent}; }}
QRadioButton::indicator {{ width: 16px; height: 16px; border-radius: 8px;
    border: 1px solid {border}; background-color: {bg_soft}; }}
QRadioButton::indicator:checked {{ background-color: {accent}; border-color: {accent}; }}
QSlider::groove:horizontal {{ height: 6px; background: {border}; border-radius: 3px; }}
QSlider::handle:horizontal {{ width: 16px; margin: -6px 0; border-radius: 8px; background: {accent}; }}
QSlider::sub-page:horizontal {{ background: {accent}; border-radius: 3px; }}
QGroupBox {{
    border: 1px solid {border}; border-radius: 10px; margin-top: 10px;
    padding: 12px 10px 10px 10px; font-size: {fs(11)}pt; color: {fg_dim};
}}
QGroupBox::title {{ subcontrol-origin: margin; left: 12px; padding: 0 6px; color: {accent}; }}
QTabWidget::pane {{ border: 1px solid {border}; border-radius: 10px; top: -1px; }}
QTabBar::tab {{
    background: transparent; color: {fg_dim}; padding: 8px 18px;
    border: none; border-bottom: 2px solid transparent; font-size: {fs(11)}pt;
}}
QTabBar::tab:selected {{ color: {accent}; border-bottom: 2px solid {accent}; }}
QTabBar::tab:hover {{ color: {fg}; }}
QMessageBox {{ background-color: {bg}; }}
QMessageBox QLabel {{ color: {fg}; font-size: {fs(12)}pt; }}
QToolTip {{
    background-color: {bg_soft}; color: {fg}; border: 1px solid {accent}; padding: 6px;
    font-size: {fs(10)}pt;
}}
"""
    if touch:
        qss += f"""
/* 触屏模式：更大的可点击目标与滚动条 */
QPushButton {{ min-height: 42px; padding: 10px 24px; font-size: {fs(13)}pt; border-radius: 12px; }}
QPushButton#accent, QPushButton#danger {{ min-height: 44px; }}
QLineEdit, QSpinBox, QComboBox {{ min-height: 34px; padding: 10px 12px; font-size: {fs(12)}pt; }}
QPlainTextEdit {{ padding: 10px; font-size: {fs(11)}pt; }}
QTableWidget {{ font-size: {fs(12)}pt; }}
QTableWidget::item {{ padding: 14px 8px; }}
QTableWidget#editTable::item {{ padding: 4px 6px; }}
QHeaderView::section {{ padding: 12px 8px; font-size: {fs(12)}pt; }}
QCheckBox, QRadioButton {{ spacing: 12px; font-size: {fs(13)}pt; padding: 4px 0px; }}
QCheckBox::indicator {{ width: 24px; height: 24px; border-radius: 6px; }}
QRadioButton::indicator {{ width: 22px; height: 22px; border-radius: 11px; }}
QScrollBar:vertical {{ width: 18px; }}
QScrollBar:horizontal {{ height: 18px; }}
QScrollBar::handle:vertical, QScrollBar::handle:horizontal {{ border-radius: 9px; min-height: 48px; min-width: 48px; }}
QSlider::groove:horizontal {{ height: 10px; border-radius: 5px; }}
QSlider::handle:horizontal {{ width: 30px; margin: -10px 0; border-radius: 15px; }}
QTabBar::tab {{ padding: 12px 22px; font-size: {fs(12)}pt; }}
QMessageBox QPushButton {{ min-height: 40px; }}
QMenu::item {{ padding: 10px 28px; }}
"""
    return qss
