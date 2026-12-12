"""大屏场次调度：显示哪些科目、自动跟随哪场考试（纯函数，便于测试）。"""

from datetime import datetime

from .timeutil import (
    next_occurrence,
    normalize_date,
    session_state,
    subject_status,
)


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


def exam_switch_needed(current_uid, target_exam, current_state, target_state):
    """自动跟随是否该切屏：当前考试已无场次，或目标考试正在开考。

    正在显示的考试还在进行时绝不抢屏（多个考场同时考试时不会来回跳）；
    上一场结束后切到下一场，也不会在休息时段抢走用户手动选中的考试。
    """
    if target_exam is None:
        return False
    target_uid = (target_exam.get("uid") or "").strip()
    if not target_uid or target_uid == (current_uid or "").strip():
        return False
    if current_state and current_state.get("current") is not None:
        return False
    if target_state and target_state.get("current") is not None:
        return True
    if not current_state or current_state.get("finished"):
        return True
    return False


def next_occurrence_text(subj, now=None):
    """“明日 09:00 / 12-07 09:00”这样的下一场描述，供大屏摘要使用。"""
    now = now or datetime.now()
    occ = next_occurrence(subj, now)
    if occ is None:
        return ""
    days = (occ.date() - now.date()).days
    if days == 0:
        prefix = "今天 "
    elif days == 1:
        prefix = "明日 "
    else:
        prefix = occ.strftime("%m-%d ") if occ.year == now.year else occ.strftime("%Y-%m-%d ")
    return prefix + occ.strftime("%H:%M")
