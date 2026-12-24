"""访谈存储。终稿与定时保存落盘，未结束的记录可由主窗口续接。"""
from dataclasses import dataclass, field, asdict
from datetime import datetime
import json
import sqlite3
import time
from uuid import uuid4


def stamp():
    return datetime.now().strftime("%H:%M:%S")


def elapsed(seconds):
    seconds = int(seconds)
    return f"{seconds//3600:02d}:{seconds//60%60:02d}:{seconds%60:02d}"


@dataclass
class Interview:
    company: str = ""
    job: str = ""
    jd: str = ""
    mode: str = "实时辅助"
    resume: str = ""
    scene: str = "通用面试"
    hotwords: str = ""
    sid: str = field(default_factory=lambda: uuid4().hex)
    date: str = field(default_factory=lambda: datetime.now().strftime("%Y-%m-%d %H:%M:%S"))
    seconds: int = 0
    turns: list = field(default_factory=list)
    transcript: list = field(default_factory=list)
    notes: str = ""
    weak: str = ""
    review: str = ""
    ended: bool = False
    record_name: str = ""

    def question(self, text):
        t = dict(q=text.strip(), at=stamp(), answer="", short="", detail="", more="",
                 extra="", source="", model="", origin="")
        self.turns.append(t)
        return t

    @property
    def title(self):
        return self.record_name or " · ".join(filter(None, (self.company, self.job))) or self.mode

    def record(self, source, text):
        self.transcript.append(dict(who=source, text=text, at=stamp(), turn=len(self.turns)-1))

    def sync_mic(self, index):
        if 0 <= index < len(self.turns):
            self.turns[index]["answer"] = "\n".join(r["text"] for r in self.transcript
                                            if r["who"] == "mic" and r["turn"] == index)


class Store:
    def __init__(self, directory):
        self.db = sqlite3.connect(directory/"sessions.sqlite3")
        self.db.execute("PRAGMA secure_delete=ON")
        self.db.execute("CREATE TABLE IF NOT EXISTS interviews(sid TEXT PRIMARY KEY, date TEXT, content TEXT)")

    def save(self, session):
        payload = asdict(session)
        if not session.record_name:
            payload.pop("record_name")
        data = json.dumps(payload, ensure_ascii=False)
        with self.db:
            self.db.execute("INSERT OR REPLACE INTO interviews VALUES (?,?,?)",
                            (session.sid, session.date, data))

    def load(self, sid):
        row = self.db.execute("SELECT content FROM interviews WHERE sid=?", (sid,)).fetchone()
        return Interview(**json.loads(row[0])) if row else None

    def recent(self, query="", limit=10000):
        rows = self.db.execute("""SELECT content FROM interviews WHERE instr(lower(content), lower(?))>0
                              ORDER BY date DESC,rowid DESC LIMIT ?""", (query.strip(), limit))
        return [Interview(**json.loads(content)) for content, in rows]

    def unfinished(self):
        """最新一条尚未结束的面试，供启动时询问是否继续。"""
        for interview in self.recent(limit=200):
            if not interview.ended:
                return interview
        return None

    def delete(self, ids):
        with self.db:
            self.db.executemany("DELETE FROM interviews WHERE sid=?", [(i,) for i in ids])

    def close(self):
        self.db.close()
