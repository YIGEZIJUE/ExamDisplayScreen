"""大屏场次调度：显示哪些科目、启动时选哪场考试（纯函数，便于测试）。"""

from datetime import datetime

from .timeutil import (
    next_occurrence,
    normalize_date,
    parse_minutes,
    session_state,
    subject_status,
    subject_window,
)


def format_minutes(minutes):
    """把分钟数写成“1 小时 10 分 / 25 分钟”。"""
    try:
        minutes = max(int(minutes), 0)
    except (TypeError, ValueError):
        return "-"
    if minutes <= 0:
        return "不到 1 分钟"
    if minutes < 60:
        return "%d 分钟" % minutes
    return "%d 小时 %02d 分" % (minutes // 60, minutes % 60)


def display_subjects(subjects, now=None, mode="all"):
    """按大屏展示模式裁剪科目列表。

    mode:
        all    全部（默认，向后兼容）
        today  今天 + 每日重复 + 正在进行；今天没有时退化为“最近一场”
        next   只留当前场次和下一场（适合信息量少的屏）
    """
    subjects = list(subjects or [])
    now = now or datetime.now()
    if mode not in ("today", "next"):
        return subjects
    state = session_state(subjects, now)
    if mode == "next":
        out = []
        for s in (state.get("current"), state.get("next")):
            if s and s not in out:
                out.append(s)
        return out or subjects
    today = now.strftime("%Y-%m-%d")
    keep = []
    for s in subjects:
        if subject_status(s, now) == "进行中":
            keep.append(s)
            continue
        d = normalize_date(s.get("subject_date") or "")
        if not d or d == today:
            keep.append(s)
    if not keep and state.get("next"):
        keep = [state["next"]]
    current = state.get("current")
    if current is not None and current not in keep:
        keep.insert(0, current)
    return keep or subjects


def pick_exam(exams, grouped, now=None):
    """选一场最该展示的考试：优先进行中，其次最近下一场。

    exams: [{"id", "uid", "name"}...]
    grouped: {exam_id: [subjects...]}（Database.get_all_subjects 的返回）
    返回 (exam, state)，没有可用考试时返回 (None, None)。
    """
    now = now or datetime.now()
    running = []
    upcoming = []
    for ex in exams or []:
        state = session_state(grouped.get(ex.get("id"), []), now)
        if state.get("current") is not None:
            running.append((state.get("current_end"), ex, state))
        elif state.get("next_start") is not None:
            upcoming.append((state.get("next_start"), ex, state))
    if running:
        running.sort(key=lambda item: item[0] or now)
        return running[0][1], running[0][2]
    if upcoming:
        upcoming.sort(key=lambda item: item[0] or now)
        return upcoming[0][1], upcoming[0][2]
    return None, None


def summary_text(subjects, now=None):
    """大屏顶部摘要：当前场次 / 下一场倒计时 / 全部结束。"""
    now = now or datetime.now()
    state = session_state(subjects, now)
    current = state.get("current")
    if current:
        remain = state.get("remaining") or 0
        suffix = "即将结束" if remain <= 0 else "剩余 " + format_minutes(remain)
        return "考试进行中 · 当前科目：%s · %s" % (current["name"], suffix)
    nxt = state.get("next")
    if nxt:
        minutes = state.get("until_next") or 0
        when = ""
        occ = next_occurrence(nxt, now)
        if occ is not None:
            days = (occ.date() - now.date()).days
            if days == 0:
                when = "今天 "
            elif days == 1:
                when = "明日 "
            else:
                when = occ.strftime("%m-%d ")
        return "休息时段 · 下一场：%s  %s%s 开始 · 还有 %s" % (
            nxt["name"],
            when,
            nxt["start_time"],
            format_minutes(minutes),
        )
    return "本场考试已全部结束"


def progress_view(subjects, now=None):
    """当前场次进度条的数据；没有进行中的场次时返回 None。"""
    now = now or datetime.now()
    state = session_state(subjects, now)
    current = state.get("current")
    if not current:
        return None
    start_dt, end_dt = subject_window(current, now)
    if start_dt is None or end_dt is None:
        return None
    total = max((end_dt - start_dt).total_seconds(), 1)
    elapsed = max((now - start_dt).total_seconds(), 0)
    percent = int(min(max(elapsed / total * 100, 0), 100))
    remain = state.get("remaining") or 0
    return {"percent": percent, "remaining": remain, "label": "剩余 " + format_minutes(remain)}


def subject_texts(subject):
    """大屏科目卡片上的三行文字：日期、时间/考场、备注。"""
    d = (subject.get("subject_date") or "").strip()
    d_text = "%s  " % d[5:] if d else "每日  "
    start = subject.get("start_time", "")
    end = subject.get("end_time", "")
    sm = parse_minutes(start)
    em = parse_minutes(end)
    end_text = end
    if sm is not None and em is not None and em < sm:
        end_text = "次日 " + end
    room = (subject.get("room") or "").strip()
    time_text = "%s%s - %s" % (d_text, start, end_text)
    if room:
        time_text += " · " + room
    return {
        "name": subject.get("name") or "",
        "time": time_text,
        "note": (subject.get("note") or "").strip(),
    }
