"""时间 / 日期解析、科目状态与排序、时钟格式化。

全部为纯函数，不依赖 Qt，便于单独测试。
"""

import re
import unicodedata
from datetime import datetime, timedelta

_FULLWIDTH_MAP = str.maketrans(
    {
        "：": ":", "；": ";", "，": ",", "、": ",", "。": ".",
        "／": "/", "－": "-", "—": "-", "–": "-", "～": "-", "　": " ",
        "（": "(", "）": ")", "【": "[", "】": "]",
    }
)
_HOUR_MARKERS = ("点", "點", "时", "時")
_AM_MARKERS = ("上午", "早上", "早晨", "凌晨")
_PM_MARKERS = ("下午", "晚上", "傍晚", "夜里", "夜间")

WEEKDAYS = ("星期一", "星期二", "星期三", "星期四", "星期五", "星期六", "星期日")


def to_halfwidth(text):
    """全角 / 中文标点转半角：NFKC 处理全角数字、字母、冒号，再补 NFKC 不管的标点。"""
    if text is None:
        return ""
    return unicodedata.normalize("NFKC", str(text)).strip().translate(_FULLWIDTH_MAP)


def _time_parts(value):
    """宽松解析时间 → (时, 分, 秒)，无法识别返回 None。

    支持：08:30 / 8:30 / 08:30:00 / 08：30 / ０８：３０ / 8点30分 / 8点半 /
         下午2:30 / 8:30 PM
    """
    t = to_halfwidth(value)
    if not t:
        return None
    pm = any(k in t for k in _PM_MARKERS) or re.search(r"(?i)p\.?m", t) is not None
    am = any(k in t for k in _AM_MARKERS) or re.search(r"(?i)a\.?m", t) is not None
    for k in _PM_MARKERS + _AM_MARKERS + ("中午",):
        t = t.replace(k, "")
    t = re.sub(r"(?i)[ap]\.?m\.?", "", t)
    has_marker = False
    for ch in _HOUR_MARKERS:
        if ch in t:
            has_marker = True
            t = t.replace(ch, ":")
    t = t.replace("半", "30").replace("分", "").replace("整", "").replace(" ", "")
    if not t or t.startswith(":"):
        return None
    if t.endswith(":"):
        t += "0"
    bits = t.split(":")
    if len(bits) > 3:
        return None
    try:
        nums = [int(b) if b else 0 for b in bits]
    except ValueError:
        return None
    if len(nums) == 1:
        if not has_marker:  # 纯数字不当时间，避免把“2026”误判成 20:26
            return None
        nums.append(0)
    if len(nums) == 2:
        nums.append(0)
    h, m, s = nums
    if not (0 <= h < 24 and 0 <= m < 60 and 0 <= s < 60):
        return None
    if pm and h < 12:
        h += 12
    elif am and h == 12:
        h = 0
    return h, m, s


def parse_minutes(hhmm):
    """'HH:MM'（含中文 / 全角写法）→ 当天分钟数，无效返回 None。"""
    parts = _time_parts(hhmm)
    if parts is None:
        return None
    return parts[0] * 60 + parts[1]


def normalize_hhmm(value):
    """把时间统一成 'HH:MM' 规范写法；无法识别返回 None。"""
    parts = _time_parts(value)
    if parts is None:
        return None
    return "%02d:%02d" % (parts[0], parts[1])


def validate_hhmm(hhmm):
    return parse_minutes(hhmm) is not None


def normalize_date(d):
    """把各种常见日期写法归一化为 YYYY-MM-DD；空返回空串。"""
    d = to_halfwidth(d)
    if not d:
        return ""
    d = d.replace("年", "-").replace("月", "-").replace("日", "").replace("号", "")
    for sep in ("/", "\\", ".", "；", "，", "。", "、", ":", "_", " "):
        d = d.replace(sep, "-")
    d = re.sub(r"-{2,}", "-", d).strip("-")
    parts = [p for p in d.split("-") if p]
    if len(parts) == 3:
        y, mo, dd = parts
        if mo.isdigit() and len(mo) == 1:
            mo = "0" + mo
        if dd.isdigit() and len(dd) == 1:
            dd = "0" + dd
        d = f"{y!s}-{mo!s}-{dd!s}"
    elif len(d) == 8 and d.isdigit():
        d = f"{d[0:4]!s}-{d[4:6]!s}-{d[6:8]!s}"
    return d


def validate_date(d):
    """校验日期 YYYY-MM-DD；空字符串（每日重复）返回 True。"""
    d = normalize_date(d)
    if not d:
        return True
    try:
        datetime.strptime(d, "%Y-%m-%d")
        return True
    except ValueError:
        return False


def _window_on(day, start, end):
    """在指定日期上展开 [start, end) 的绝对时间窗；结束早于开始视为跨到次日。"""
    start_dt = day.replace(hour=start // 60, minute=start % 60, second=0, microsecond=0)
    end_dt = day.replace(hour=end // 60, minute=end % 60, second=0, microsecond=0)
    if end_dt <= start_dt:
        end_dt += timedelta(days=1)
    return start_dt, end_dt


def subject_window(subj, now=None):
    """返回科目“本次”的绝对时间窗 (开始, 结束)。

    - 指定日期：按日期 + 起止时间展开，跨天时结束落在次日；
    - 日期留空（每日重复）：先找包含 now 的今天 / 昨天两个候选窗，
      都不包含时返回今天的窗（供“下一场”计算使用）。
    - 时间无法解析或开始等于结束时返回 (None, None)。
    """
    now = now or datetime.now()
    start = parse_minutes(subj.get("start_time"))
    end = parse_minutes(subj.get("end_time"))
    if start is None or end is None or start == end:
        return None, None
    d = normalize_date(subj.get("subject_date") or "")
    if d:
        try:
            day = datetime.strptime(d, "%Y-%m-%d")
        except ValueError:
            return None, None
        return _window_on(day, start, end)
    today = now.replace(hour=0, minute=0, second=0, microsecond=0)
    today_win = _window_on(today, start, end)
    yesterday_win = _window_on(today - timedelta(days=1), start, end)
    if today_win[0] <= now < today_win[1]:
        return today_win
    if yesterday_win[0] <= now < yesterday_win[1]:
        return yesterday_win
    return today_win


def subject_end_datetime(subj, now=None):
    """本次结束的绝对时间；无法解析返回 None。"""
    return subject_window(subj, now)[1]


def subject_status(subj, now=None):
    """返回科目当前状态：未开始 / 进行中 / 已结束 / 未知。

    指定日期时按“日期 + 起止时间”换算绝对时间窗，结束早于开始视为跨到次日，
    因此 22:00-02:00 这类科目在次日 01:00 仍判为“进行中”。
    """
    now = now or datetime.now()
    start_dt, end_dt = subject_window(subj, now)
    if start_dt is None:
        return "未知"
    if now < start_dt:
        return "未开始"
    if now < end_dt:
        return "进行中"
    return "已结束"


def next_occurrence(subj, now):
    """计算科目下一次开始的 datetime；每日重复或已指定日期。"""
    start = parse_minutes(subj.get("start_time"))
    if start is None:
        return None
    d = normalize_date(subj.get("subject_date") or "")
    if d:
        try:
            return datetime.strptime(d, "%Y-%m-%d").replace(
                hour=start // 60, minute=start % 60, second=0, microsecond=0
            )
        except ValueError:
            return None
    occ = now.replace(hour=start // 60, minute=start % 60, second=0, microsecond=0)
    if occ > now:
        return occ
    return occ + timedelta(days=1)


def session_state(subjects, now=None):
    """汇总一组科目的当前场次状态（纯函数，供大屏与自动跟随使用）。

    返回 dict：
        current       进行中的科目（没有则为 None）
        current_end   当前场次结束时间
        remaining     当前场次剩余分钟数
        next          下一场科目
        next_start    下一场开始时间
        until_next    距离下一场开始的分钟数
        finished      是否全部结束（无进行中且无未来场次）
    """
    now = now or datetime.now()
    current = None
    current_end = None
    next_subj = None
    next_start = None
    for s in subjects or []:
        status = subject_status(s, now)
        if status == "进行中":
            end_dt = subject_end_datetime(s, now)
            if end_dt is not None and (current_end is None or end_dt < current_end):
                current, current_end = s, end_dt
            elif current is None:
                current = s
            continue
        occ = next_occurrence(s, now)
        if occ is not None and occ > now and (next_start is None or occ < next_start):
            next_subj, next_start = s, occ
    remaining = None
    if current_end is not None:
        remaining = max(int((current_end - now).total_seconds() // 60), 0)
    until_next = None
    if next_start is not None:
        until_next = max(int((next_start - now).total_seconds() // 60), 0)
    return {
        "current": current,
        "current_end": current_end,
        "remaining": remaining,
        "next": next_subj,
        "next_start": next_start,
        "until_next": until_next,
        "finished": current is None and next_start is None,
    }


def exam_date_range(subjects):
    """返回考试日期范围描述：'每日' / 'MM-DD' / 'MM-DD ~ MM-DD'。"""
    dates = sorted(
        {
            d
            for d in (normalize_date(s.get("subject_date") or "") for s in subjects)
            if d and validate_date(d)
        }
    )
    if not dates:
        return "每日"
    short = [d[5:] for d in dates]
    return short[0] + (" ~ " + short[-1] if len(short) > 1 else "")


def subject_sort_key(subj):
    """排序键：每日重复（无日期）科目在前，其次按日期、开始时间、id 排序。"""
    d = normalize_date(subj.get("subject_date") or "")
    start = parse_minutes(subj.get("start_time"))
    try:
        sid = int(subj.get("id") or 0)
    except (TypeError, ValueError):
        sid = 0
    return (
        0 if not d else 1,
        d,
        24 * 60 if start is None else start,
        sid,
    )


def sort_subjects(subjects):
    """按“日期 → 开始时间”排序；时间统一换算成分钟，'8:30' 不会排到 '10:00' 之后。"""
    return sorted(subjects, key=subject_sort_key)


def exam_today_status(subjects, now=None):
    """主界面“今日状态”：考试进行中 / 非考试时段 / 未开考 / 已结束 / 未安排。"""
    now = now or datetime.now()
    today = now.strftime("%Y-%m-%d")
    any_today = has_future = has_past = False
    for s in subjects:
        if subject_status(s, now) == "进行中":
            return "考试进行中"
        d = normalize_date(s.get("subject_date") or "")
        if d == today or not d:
            any_today = True
        elif d > today:
            has_future = True
        else:
            has_past = True
    if any_today:
        return "非考试时段"
    if has_future:
        return "未开考"
    if has_past:
        return "已结束"
    return "未安排"


def subject_minutes(subj):
    """返回该科目的时长（分钟），跨天按 +24h 计；无法解析返回 0。"""
    start = parse_minutes(subj.get("start_time"))
    end = parse_minutes(subj.get("end_time"))
    if start is None or end is None:
        return 0
    if end <= start:
        end += 24 * 60
    return end - start


def format_clock(now, clock_24h=True, show_seconds=True):
    """按设置格式化时钟文本。"""
    if clock_24h:
        text = "%02d:%02d" % (now.hour, now.minute)
    else:
        text = "%s %d:%02d" % ("上午" if now.hour < 12 else "下午", now.hour % 12 or 12, now.minute)
    if show_seconds:
        text += ":%02d" % now.second
    return text


def format_date(now):
    return "%d年%02d月%02d日  %s" % (
        now.year, now.month, now.day, WEEKDAYS[now.weekday()]
    )


def next_tick_delay(now, show_seconds=True):
    """距离下一个刷新边界（整秒 / 整分）的毫秒数，用于对齐刷新、避免走秒抖动。"""
    ms = now.microsecond // 1000
    if show_seconds:
        return 1000 - ms
    return 60000 - (now.second * 1000 + ms)
