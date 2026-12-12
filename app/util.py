"""配置值容错转换：手工改坏 config.json 也不至于启动崩溃。"""


def as_int(value, default=1280):
    try:
        return int(value)
    except (TypeError, ValueError):
        return default


def as_bool(value, default=False):
    if isinstance(value, str):
        return value.strip().lower() in ("1", "true", "yes", "on")
    if isinstance(value, (int, float)):
        return value != 0
    return bool(value) if value is not None else default


def as_float(value, default=1.0):
    try:
        v = float(value)
    except (TypeError, ValueError):
        return default
    return v
