"""从已保存的本人作答整理复盘输入，或在空白题单的临时快照中恢复对话。"""
from datetime import time
import json
from .spoken_case import resolves_prediction


# 本机模型还需为任务、岗位信息及输出留出窗口。按实际序列化长度分配预算。
REVIEW_CHARS = 4800
_RECENT = 8
_MAX_TURNS = 96


def _excerpt(text, limit):
    if len(text) <= limit:
        return text
    head = limit // 2
    return text[:head] + "…" + text[len(text) - (limit - head - 1):]


def review_history(turns):
    """尽量保留每题的开头和结论，短题节省的空间留给较长的回答。"""
    count = len(turns)
    indices = range(count)
    if count > _MAX_TURNS:
        # 超长面试保留末尾完整的追问链，前段按原顺序抽样，题号仍对应原记录。
        samples = _MAX_TURNS - _RECENT
        indices = [i * (count - _RECENT) // samples for i in range(samples)]
        indices.extend(range(count - _RECENT, count))
    items = []
    for index in indices:
        turn = turns[index]
        question = " ".join(turn["q"].split())
        answer = " ".join(turn.get("answer", "").split()) or "未作答"
        items.append((index + 1, question, answer))

    def summarize(limit):
        early, recent = [], []
        for number, question, answer in items:
            # 长题优先为本人回答留出约三分之二的空间。
            q_limit = max(limit // 3, limit - len(answer))
            q = _excerpt(question, q_limit)
            a = _excerpt(answer, limit - len(q))
            if number <= count - _RECENT:
                early.append(f"第{number}题 {q} / 用户作答：{a}")
            else:
                recent.append(dict(题号=number, 问题=q, 用户作答=a))
        data = dict(较早摘要=early, 最近对话=recent)
        if count > len(items):
            data["节选题数"] = len(items)
        return data

    # 同一个上限适用于所有题。按 JSON 长度计入题号、分隔符和转义开销。
    low, high = 3, REVIEW_CHARS
    while low < high:
        limit = (low + high + 1) // 2
        if len(json.dumps(summarize(limit), ensure_ascii=False)) <= REVIEW_CHARS:
            low = limit
        else:
            high = limit - 1
    return summarize(low)


def rebuild_turns(session, detector):
    """仅补全没有任何问题的复盘快照，始终按终稿到达顺序处理两条声道。"""
    if session.turns:
        return
    previous = None
    day = 0
    for index, row in enumerate(session.transcript):
        try:
            clock = time.fromisoformat(row.get("at", ""))
        except (TypeError, ValueError):
            now = previous + 3 if previous is not None else 0
        else:
            now = day + clock.hour * 3600 + clock.minute * 60 + clock.second
            if previous is not None and previous - now > 12 * 3600:
                day += 86400
                now += 86400
            if previous is not None:
                now = max(now, previous)
        previous = now
        if row["who"] == "system":
            if detector.extend_decision(session, index, now):
                continue
            for question in detector.feed_many(row["text"], now=now):
                if session.turns and resolves_prediction(session.turns[-1], question):
                    session.turns[-1]["q"] = question
                    session.turns[-1]["transcript_rows"].append(index)
                    continue
                turn = session.question(question)
                turn["at"] = row.get("at") or ""
                turn["transcript_rows"] = [index]
        elif row["who"] == "mic":
            detector.candidate(row["text"], now=now)
            if session.turns:
                turn = session.turns[-1]
                turn["answer"] = (turn["answer"] + "\n" + row["text"]).strip()
