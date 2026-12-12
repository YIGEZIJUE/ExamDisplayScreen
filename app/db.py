"""SQLite 数据访问：考试 / 科目 CRUD、结构迁移、导出与整体替换。

v5 起每场考试有稳定的 ``uid``：集控下发按 uid 匹配，控制端改名也不会让
显示端丢失“当前正在显示的考试”；整体替换不再删表重建，考试主键保持稳定。
"""

import logging
import sqlite3
import uuid

from .paths import DB_PATH
from .timeutil import normalize_date, normalize_hhmm, sort_subjects, validate_date

SCHEMA_VERSION = 2

SCHEMA_EXAMS = """CREATE TABLE IF NOT EXISTS exams (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    uid TEXT DEFAULT '',
    name TEXT NOT NULL UNIQUE
)"""

SCHEMA_SUBJECTS = """CREATE TABLE IF NOT EXISTS subjects (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    exam_id INTEGER NOT NULL,
    name TEXT NOT NULL,
    room TEXT DEFAULT '',
    start_time TEXT NOT NULL,
    end_time TEXT NOT NULL,
    subject_date TEXT DEFAULT '',
    note TEXT DEFAULT '',
    FOREIGN KEY(exam_id) REFERENCES exams(id) ON DELETE CASCADE
)"""

SCHEMA_META = """CREATE TABLE IF NOT EXISTS meta (
    key TEXT PRIMARY KEY,
    value TEXT
)"""


def new_uid():
    return uuid.uuid4().hex


class Database:
    def __init__(self, path=None):
        self.path = path or DB_PATH
        self.conn = sqlite3.connect(self.path)
        self.conn.row_factory = sqlite3.Row
        self._init_db()
        self._migrate_schema()
        self._migrate_data()

    # ---------- 初始化 / 迁移 ----------
    def _init_db(self):
        c = self.conn.cursor()
        try:
            c.execute(SCHEMA_EXAMS)
            c.execute(SCHEMA_SUBJECTS)
            c.execute(SCHEMA_META)
            c.execute("CREATE INDEX IF NOT EXISTS idx_subjects_exam ON subjects(exam_id)")
            c.execute("PRAGMA foreign_keys=ON")
            # 这条 PRAGMA 会返回一行，必须取走，否则语句一直处于“进行中”，后续 commit 会报
            # “cannot commit transaction - SQL statements in progress”
            c.execute("PRAGMA journal_mode=WAL").fetchall()
            self.conn.commit()
        finally:
            c.close()

    def _table_columns(self, table):
        c = self.conn.cursor()
        try:
            return [r[1] for r in c.execute("PRAGMA table_info(%s)" % table).fetchall()]
        finally:
            c.close()

    def _migrate_schema(self):
        """把 v1/v2 时代的库升级到当前结构（幂等，重复执行无副作用）。"""
        changed = False
        cols = self._table_columns("exams")
        if "uid" not in cols:
            self.conn.execute("ALTER TABLE exams ADD COLUMN uid TEXT DEFAULT ''")
            changed = True
        sub_cols = self._table_columns("subjects")
        for col in ("room", "note"):
            if col not in sub_cols:
                self.conn.execute("ALTER TABLE subjects ADD COLUMN %s TEXT DEFAULT ''" % col)
                changed = True
        # 老数据补 uid（按 id 顺序生成，保证同一行每次启动都拿到同一个值）
        rows = self.conn.execute(
            "SELECT id FROM exams WHERE uid IS NULL OR uid='' ORDER BY id"
        ).fetchall()
        for r in rows:
            self.conn.execute("UPDATE exams SET uid=? WHERE id=?", (new_uid(), r["id"]))
            changed = True
        self.conn.execute(
            "CREATE UNIQUE INDEX IF NOT EXISTS idx_exams_uid ON exams(uid)"
        )
        if changed:
            self.conn.commit()
        self.conn.execute(
            "INSERT INTO meta(key, value) VALUES('schema_version', ?) "
            "ON CONFLICT(key) DO UPDATE SET value=excluded.value",
            (str(SCHEMA_VERSION),),
        )
        self.conn.execute("PRAGMA user_version=%d" % SCHEMA_VERSION)
        self.conn.commit()

    def _migrate_data(self):
        """把历史数据里的时间 / 日期统一成规范写法（仅在能正确解析时改写）。"""
        cur = self.conn.cursor()
        try:
            rows = cur.execute(
                "SELECT id, start_time, end_time, subject_date FROM subjects"
            ).fetchall()
        finally:
            cur.close()
        updates = []
        for r in rows:
            start = normalize_hhmm(r["start_time"])
            end = normalize_hhmm(r["end_time"])
            if start is None or end is None:
                continue
            date = normalize_date(r["subject_date"] or "")
            if not validate_date(date):
                date = r["subject_date"] or ""
            if (start, end, date) != (r["start_time"], r["end_time"], r["subject_date"] or ""):
                updates.append((start, end, date, r["id"]))
        if not updates:
            return
        c = self.conn.cursor()
        try:
            c.executemany(
                "UPDATE subjects SET start_time=?, end_time=?, subject_date=? WHERE id=?",
                updates,
            )
            self.conn.commit()
        finally:
            c.close()
        logging.info("已把 %d 条历史科目的时间/日期统一为规范写法", len(updates))

    # ---------- 查询 ----------
    def get_exams(self):
        c = self.conn.cursor()
        rows = c.execute(
            "SELECT e.id, e.uid, e.name, COUNT(s.id) AS subj_count FROM exams e "
            "LEFT JOIN subjects s ON s.exam_id = e.id GROUP BY e.id ORDER BY e.id"
        ).fetchall()
        return [dict(r) for r in rows]

    def get_exam(self, exam_id):
        c = self.conn.cursor()
        r = c.execute("SELECT * FROM exams WHERE id=?", (exam_id,)).fetchone()
        return dict(r) if r else None

    def get_exam_by_uid(self, uid):
        if not uid:
            return None
        c = self.conn.cursor()
        r = c.execute("SELECT * FROM exams WHERE uid=?", (uid,)).fetchone()
        return dict(r) if r else None

    def exam_name_exists(self, name, exclude_id=None):
        c = self.conn.cursor()
        if exclude_id is None:
            r = c.execute("SELECT 1 FROM exams WHERE name=?", (name,)).fetchone()
        else:
            r = c.execute(
                "SELECT 1 FROM exams WHERE name=? AND id<>?", (name, exclude_id)
            ).fetchone()
        return r is not None

    def get_subjects(self, exam_id):
        c = self.conn.cursor()
        rows = c.execute("SELECT * FROM subjects WHERE exam_id=?", (exam_id,)).fetchall()
        return sort_subjects([dict(r) for r in rows])

    def get_all_subjects(self):
        """一次性取回所有科目并按考试分组，避免列表页 N+1 查询。"""
        c = self.conn.cursor()
        rows = c.execute("SELECT * FROM subjects").fetchall()
        grouped = {}
        for r in rows:
            grouped.setdefault(r["exam_id"], []).append(dict(r))
        return {k: sort_subjects(v) for k, v in grouped.items()}

    # ---------- 写入 ----------
    @staticmethod
    def _subject_values(s):
        """把科目统一成规范写法后入库：时间 HH:MM、日期 YYYY-MM-DD。"""
        start = normalize_hhmm(s.get("start")) or (s.get("start") or "")
        end = normalize_hhmm(s.get("end")) or (s.get("end") or "")
        return (
            s.get("name") or "",
            (s.get("room") or "").strip(),
            start,
            end,
            normalize_date(s.get("date", "")),
            (s.get("note") or "").strip(),
        )

    def _insert_subjects(self, c, exam_id, subjects):
        for s in subjects or []:
            c.execute(
                "INSERT INTO subjects(exam_id, name, room, start_time, end_time, subject_date, note) "
                "VALUES(?,?,?,?,?,?,?)",
                (exam_id,) + self._subject_values(s),
            )

    def add_exam(self, name, subjects, uid=None):
        c = self.conn.cursor()
        with self.conn:
            c.execute(
                "INSERT INTO exams(uid, name) VALUES(?, ?)", (uid or new_uid(), name)
            )
            exam_id = c.lastrowid
            self._insert_subjects(c, exam_id, subjects)
        return exam_id

    def update_exam(self, exam_id, name, subjects, uid=None):
        c = self.conn.cursor()
        with self.conn:
            if uid:
                c.execute("UPDATE exams SET name=?, uid=? WHERE id=?", (name, uid, exam_id))
            else:
                c.execute("UPDATE exams SET name=? WHERE id=?", (name, exam_id))
            c.execute("DELETE FROM subjects WHERE exam_id=?", (exam_id,))
            self._insert_subjects(c, exam_id, subjects)

    def delete_exam(self, exam_id):
        c = self.conn.cursor()
        with self.conn:
            c.execute("DELETE FROM subjects WHERE exam_id=?", (exam_id,))
            c.execute("DELETE FROM exams WHERE id=?", (exam_id,))

    # ---------- 集控同步用 ----------
    def export_exams(self):
        """导出全部考试与科目，便于下发 / 备份。"""
        out = []
        grouped = self.get_all_subjects()
        for ex in self.get_exams():
            out.append(
                {
                    "uid": ex.get("uid") or "",
                    "name": ex["name"],
                    "subjects": [
                        {
                            "name": s["name"],
                            "room": s.get("room") or "",
                            "start": s["start_time"],
                            "end": s["end_time"],
                            "date": s["subject_date"] or "",
                            "note": s.get("note") or "",
                        }
                        for s in grouped.get(ex["id"], [])
                    ],
                }
            )
        return out

    def replace_all(self, exams):
        """用下发内容同步本地数据（事务内，失败自动回滚）。

        以 ``uid`` 为主要身份、名称兜底：保留下来的考试 id 不变，
        显示端“当前正在看哪场考试”就不会因为一次同步失效。
        """
        incoming = []
        seen_uids = set()
        seen_names = set()
        for ex in exams or []:
            name = (ex.get("name") or "").strip()
            if not name:
                continue
            uid = (ex.get("uid") or "").strip() or new_uid()
            if uid in seen_uids or name in seen_names:
                continue
            seen_uids.add(uid)
            seen_names.add(name)
            subjects = [
                s for s in (ex.get("subjects") or []) if (s.get("name") or "").strip()
            ]
            incoming.append((uid, name, subjects))

        c = self.conn.cursor()
        with self.conn:
            local = c.execute("SELECT id, uid, name FROM exams").fetchall()
            by_uid = {r["uid"]: r for r in local if r["uid"]}
            by_name = {r["name"]: r for r in local}
            # 先删掉下发内容里没有的本地考试，避免重名冲突
            keep_ids = set()
            for uid, name, _subjects in incoming:
                row = by_uid.get(uid) or by_name.get(name)
                if row:
                    keep_ids.add(row["id"])
            for r in local:
                if r["id"] not in keep_ids:
                    c.execute("DELETE FROM subjects WHERE exam_id=?", (r["id"],))
                    c.execute("DELETE FROM exams WHERE id=?", (r["id"],))

            for uid, name, subjects in incoming:
                row = by_uid.get(uid) or by_name.get(name)
                if row:
                    c.execute(
                        "UPDATE exams SET name=?, uid=? WHERE id=?",
                        (name, row["uid"] or uid, row["id"]),
                    )
                    exam_id = row["id"]
                    c.execute("DELETE FROM subjects WHERE exam_id=?", (exam_id,))
                else:
                    c.execute("INSERT INTO exams(uid, name) VALUES(?,?)", (uid, name))
                    exam_id = c.lastrowid
                self._insert_subjects(c, exam_id, subjects)
        return len(incoming)

    def close(self):
        try:
            self.conn.close()
        except Exception:
            pass


def read_exams_standalone(db_path):
    """给集控服务端线程用的只读查询：独立连接，避免跨线程复用 UI 的连接。"""
    conn = sqlite3.connect(db_path)
    try:
        conn.row_factory = sqlite3.Row
        exams = conn.execute("SELECT id, uid, name FROM exams ORDER BY id").fetchall()
        subs = conn.execute("SELECT * FROM subjects").fetchall()
        grouped = {}
        for s in subs:
            grouped.setdefault(s["exam_id"], []).append(dict(s))
        out = []
        for ex in exams:
            out.append(
                {
                    "uid": ex["uid"] or "",
                    "name": ex["name"],
                    "subjects": [
                        {
                            "name": s["name"],
                            "room": s.get("room") or "",
                            "start": s["start_time"],
                            "end": s["end_time"],
                            "date": s["subject_date"] or "",
                            "note": s.get("note") or "",
                        }
                        for s in sort_subjects(grouped.get(ex["id"], []))
                    ],
                }
            )
        return out
    finally:
        conn.close()
