"""仅在本地工作的简历库和按岗位隔离的混合检索。"""

from collections import Counter
from contextlib import contextmanager
from dataclasses import dataclass
from hashlib import sha256
from pathlib import Path
import re
import sqlite3
import unicodedata
import zlib

import numpy as np

from .documents import chunks, clean_text, sections


KINDS = ("技术笔记", "毕业设计", "项目报告", "课程设计报告", "常见面试题", "自我介绍",
         "个人经历", "岗位描述", "公司介绍", "自定义问答", "其他")
_ALIASES = (
    ("fpga", "现场可编程门阵列"), ("mcu", "单片机", "微控制器"),
    ("毕业设计", "毕设", "课程设计", "课设"),
    ("uart", "异步串口", "串口"), ("i2c", "iic", "i²c"),
    ("spi", "串行外设接口"), ("adc", "模数转换", "模数转换器"),
    ("dac", "数模转换", "数模转换器"), ("dma", "直接内存访问", "直接存储器访问"),
    ("pcb", "印刷电路板"), ("pwm", "脉宽调制", "脉冲宽度调制"),
    ("rtos", "实时操作系统"), ("cdc", "跨时钟域", "时钟域交叉"),
    ("interrupt", "中断"), ("mutex", "互斥锁"), ("deadlock", "死锁"),
    ("embedded", "嵌入式"), ("cache", "高速缓存"), ("fifo", "先进先出"),
)
_STOP = set("什么 么是 为什 如何 怎样 怎么 能否 你的 当前 可以 讲讲 谈谈 请问 介绍 一下 的是 的一 "
            "实现 使用 采用 通过 负责 这个 哪些 应该 具体 主要 用于 一个 进行 需要 方式 方案 "
            "the a an i your what is in of how can you to on with please".split())
_REQUEST_PREFIX = r"(?:(?:请|麻烦|帮我|你可以|你能|能不能|能否|可以|可不可以|想请你|那你)[，, ]*)*"
_REQUEST_END = r"[吧啊呀呢吗嘛哦哈啦～~]*[。？?！!]*$"
_RESUME_DOC = r"(?:个人)?简历"
_GRAD_DOC = r"(?:毕业设计|毕设|毕业论文|课程设计|课设)"
_PROFILE = re.compile(
    rf"自我介绍|介绍.{{0,4}}自己|个人简介|个人背景|介绍.{{0,4}}简历|模拟面试|introduce yourself|about yourself|"
    rf"{_REQUEST_PREFIX}(?:详细|简单|简要|具体|大概)?"
    rf"(?:调取|打开|查看|读取|展示|看看|看一下|发一下|发我|发给我|给我看一下|给我|说一下|说说|讲讲|讲一下|讲一讲|谈谈|聊一下|聊聊|介绍一下|介绍|概述|梳理)"
    rf"(?:一下|下|一点)?(?:给我)?(?:看看)?(?:我的|我|本人的|你|你的|您的)?{_RESUME_DOC}(?:的)?(?:内容|信息|情况|概况|全文)?{_REQUEST_END}|"
    rf"{_REQUEST_PREFIX}(?:我的|我|本人的|你|你的|您的)?{_RESUME_DOC}(?:的)?"
    rf"(?:内容|信息|介绍|概况|全文|整体|是什么|有什么内容|里有什么|里有哪些|里有哪些内容|上有哪些|上有什么|里写了什么|上写了什么|写了什么|写了哪些内容|"
    rf"亮点是什么|亮点有哪些|有什么亮点|发我看看|发给我看看|给我看看|给我看一下|发我一下|发给我)?(?:内容)?{_REQUEST_END}",
    re.I,
)
_TOPICS = {
    "实习": re.compile(r"实习|\binternships?\b", re.I),
    "获奖": re.compile(r"获奖|奖项|奖学金|得奖|拿过.{0,3}奖|[一二三特]等奖|金奖|银奖|铜奖|\bawards?\b", re.I),
    "竞赛": re.compile(r"竞赛|比赛|大赛|\bcompetitions?\b", re.I),
    "工作": re.compile(r"工作经历|工作经验|任职经历|\bwork experience\b", re.I),
    "教育": re.compile(
        r"教育背景|教育经历|学历|毕业院校|大学(?:的时候|期间|阶段|里)?(?:学|修|上|的)|"
        r"(?:修了|修过|学了|学过|上过|哪些|什么)(?:哪些|什么|啥)?(?:课|课程)|专业课|主修|选修|"
        r"四六级|英语[四六]级|成绩|补考|数电|模电|\beducation\b", re.I),
    "毕业设计": re.compile(r"毕业设计|毕设|毕业论文|课程设计|课设"),
    "校园": re.compile(r"校园经历|社团经历|校园活动|志愿服务"),
}
# 本人资料的“整体介绍”请求：只匹配询问材料本身的说法，具体技术追问仍走常规检索。
_OVERVIEW = re.compile(
    rf"^{_REQUEST_PREFIX}(?:详细|简单|大概|具体|简要|重点)?"
    rf"(?:介绍一下|介绍|讲一下|讲一讲|讲讲|讲下|说一下|说说|谈谈|聊一下|聊一聊|聊聊|概述|梳理|总结|回顾|念一下|读一下)"
    rf"(?:一下|下|一点)?(?:我的|我|本人的|你自己的|你|你的|您的)?{_GRAD_DOC}(?:的)?"
    rf"(?:内容|信息|情况|概况|介绍|整体|主线|思路|框架|亮点|特色|创新点|创新|成果|主要内容)?{_REQUEST_END}"
    rf"|^{_REQUEST_PREFIX}(?:我的|我|本人的|你自己的|你|你的|您的)?{_GRAD_DOC}(?:的)?"
    rf"(?:内容|信息|介绍|概况|全文|整体|主线|思路|框架|亮点|特色|创新点|创新|成果|是什么|有什么|有哪些|"
    rf"主要内容|主要内容是什么|主要内容有哪些|主要工作|主要工作有哪些|主要做了什么|讲了什么|讲什么|是做什么的|是干什么的|主要做什么|"
    rf"做了什么|做了哪些|做了哪些工作|做了哪些事|做了什么工作|创新点是什么|创新是什么|创新点有哪些|创新有哪些|亮点是什么|亮点有哪些|"
    rf"成果是什么|成果有哪些|创新在哪里|创新在哪|有什么创新|有哪些创新|有什么成果|有哪些成果|有什么亮点|有哪些亮点|有什么特点|"
    rf"有哪些创新点|有哪些亮点|有哪些成果|有什么创新点|创新点有哪些|亮点有哪些|成果有哪些)?{_REQUEST_END}"
)
_TOPIC_ALIASES = re.compile(r"毕业设计|毕设|毕业论文|课程设计|课设")
_OVERVIEW_POSITIVE = re.compile(r"总纲|知识体系|开场|主线|口语稿|概览|概述|总结|简介|全景|精华")
_OVERVIEW_NEGATIVE = re.compile(r"追问|高频|题库|红线|避坑|问答|习题")
_PROJECT = re.compile(r"项目|\bprojects?\b", re.I)
_EMPLOYER = re.compile(r"(?:在|提到的|说到的)([a-z0-9\u4e00-\u9fff]{2,12}?)(?:的)?实习", re.I)
_EMPLOYER_GENERIC = re.compile(
    r"哪|什么|啥|哪里|哪些|某|这家|那家|该公司|^(?:那个|这个)$", re.I)
_EMPLOYER_NOUNS = {"公司", "单位", "企业", "学校", "大学", "学院", "实验室", "团队", "项目", "岗位", "部门", "公司里"}
_EMPLOYER_SUFFIX = re.compile(
    r"(?:股份)?有限公司$|有限责任公司$|集团有限公司$|集团$|公司$|科技$|网络$|信息技术$|软件$")
_ENTRY_START = re.compile(r"^\s*(?:[•●*\-]|\d+[.、])?\s*[^\s：:]{2,24}(?:实习|工作|项目)[：:]")
_SECTION_LINE = re.compile(
    r"^(?:基本信息|教育经历|教育背景|专业技能|课程设计|项目经历|项目经验|实习经历|工作经历|"
    r"竞赛经历|荣誉奖项|获奖经历|校园经历|自我评价)[：:]?$")
def _visibility(job, resume_name=None):
    resume = "d.active=1" if resume_name is None else "d.name=?"
    params = () if resume_name is None else (resume_name,)
    return (f"d.confirmed=1 AND ((d.kind='简历' AND {resume}) OR "
            "(d.kind<>'简历' AND d.name NOT LIKE '岗位练习｜%｜%' AND d.name NOT LIKE '工程练习｜%｜%' "
            "AND d.jobkey IN ('',?)))", (*params, _key(job)))


_TOKEN = re.compile(r"[a-z][a-z0-9_]*|[0-9]+[a-z]*|[\u3400-\u9fff]+")
_DIM = 2048


def _answer_focus(question: str, text: str) -> int:
    """问题问到具体属性时，优先含可核对数值/工具名的已检索片段。

    只重排已经入围的候选，不把不含问题关键词的文本凭数字提升进来，也不授予信任。
    """
    q = question.lower()
    body = text.lower()
    score = 0
    if re.search(r"时钟|主频|工作频率|多少兆|频率|mhz|ghz", q):
        # 数值必须与“系统/核心/工作时钟”等主体同句，且不是外设上限或否定说明。
        clock_value = False
        for sentence in re.split(r"[。；;\n]", body):
            if (re.search(r"\d+(?:\.\d+)?\s*(?:mhz|ghz|khz|兆|\bm\b)", sentence, re.I)
                    and re.search(r"核心时钟|系统时钟|主频|工作频率|时钟频率|时钟(?:定为|设为|设为|为|是|选用|用了)|运行在|跑在", sentence)
                    and not re.search(r"不属于|不是.{0,8}时钟|外设|flash|spi|接口.{0,8}上限|最大时钟|最高时钟", sentence, re.I)):
                clock_value = True
        if clock_value:
            score += 5
        elif re.search(r"未记载|未注明|没有写明|没有明确|未给出|不详", body) and re.search(r"时钟|主频|频率", body):
            # 明确承认“未记载”的确认片段优先于拿外设/其他频率张冠李戴。
            score += 2
        elif re.search(r"核心时钟|系统时钟|主频|工作频率", body):
            score += 1
    if re.search(r"资源|占用|lut|\bff\b|\bdsp\b|bram", q):
        if re.search(r"lut|bram|\bdsp\b|\bff\b|\b寄存器\b", body, re.I):
            score += 3
    if _eda_tool_question(question):
        if re.search(r"vivado|quartus|modelsim|matlab|verilog|vitis|sdk|eda|仿真|综合", body, re.I):
            score += 3
    if re.search(r"带宽|吞吐|速度|速率", q):
        if re.search(r"带宽|吞吐|mb/s|gb/s|bps|mbps|gbps|周期|cycles", body, re.I):
            score += 2
    if re.search(r"型号|芯片|器件|开发板|板子", q):
        if re.search(r"zynq|xc7z020|ax7z020|stm32f\d{3}|xc7|xc6|[a-z]+\d{3,}[a-z0-9]*", body, re.I):
            score += 2
    return score


def _eda_tool_question(question: str) -> bool:
    q = question or ""
    if re.search(r"版本管理|版本控制|安全工具|测试管理|项目管理|协作工具|办公|运维监控|数据库管理|CI/CD|持续集成", q, re.I):
        return False
    return bool(
        (re.search(r"EDA|Vivado|Quartus|ModelSim|MATLAB|Verilog|FPGA|硬件|嵌入式|芯片|仿真|综合|开发板", q, re.I)
         and re.search(r"软件|工具|平台|开发环境|IDE", q, re.I))
        or re.search(r"用过哪些工具|哪些工具和软件|什么工具和软件|哪些软件和工具", q))


def _expand_personal_query(question: str) -> str:
    """给本人项目事实检索补充同义属性词，只扩大确认片段的候选，不改写问题原句。"""
    q = question or ""
    extra = []
    if (re.search(r"时钟|主频|频率", q) and not re.search(r"区别|什么是|原理|怎么配置", q)
            and (re.search(r"多少|几|多大|多快|用了|运行|跑|频率", q) or re.search(r"(?:系统|核心|用户)时钟", q))):
        extra += ["核心时钟", "主频", "时钟频率", "MHz"]
    if re.search(r"资源|占用|选型|够不够|LUT|DSP|BRAM", q, re.I) and re.search(r"FPGA|资源|逻辑|芯片|LUT|DSP|BRAM", q, re.I):
        extra += ["LUT", "FF", "DSP", "BRAM", "资源"]
    if _eda_tool_question(q) and re.search(r"软件|工具|平台|开发环境|用什么.*开发|哪个.*仿真", q, re.I):
        extra += ["Vivado", "Verilog", "MATLAB", "开发工具"]
    if re.search(r"(?:几|多少)(?:个|项|路)?(?:FreeRTOS)?任务|任务(?:一共|总共)?有(?:几|多少)", q, re.I):
        extra += ["四个任务", "四任务架构", "SensorTask", "DisplayTask", "ModbusTask", "DeviceMgmtTask"]
    if extra:
        return q + " " + " ".join(dict.fromkeys(extra))
    return q


def _key(value: str):
    return "".join(unicodedata.normalize("NFKC", value).casefold().split())


PROJECT_NUMBER = re.compile(r"第\s*([一二两三四五六七八九十]|[1-9]\d*)\s*个项目")


def ordered_projects(body):
    """按简历项目栏目内可辨认的条目标题读取，忽略分页分块。"""
    body = re.sub(r"(?m)^([ \t]*)技术栈(?=[ ：:\t]+\S)", r"\1项目技术栈", body)
    for section, paragraph in sections(body):
        if section != "项目经历":
            continue
        entry = []
        for line in paragraph.splitlines()[1:]:
            line = line.strip()
            if not line:
                continue
            if (re.search(r"\d{4}[./年-]\d{1,2}\s*[–—~至-]\s*(?:\d{4}|至今)",line)
                    or re.match(r"(?:项目名称[：:]|项目[一二三四五六七八九十0-9]+[：:、])",line)):
                if entry:
                    yield "\n".join(entry)
                entry = [line]
            elif entry:
                entry.append(line)
        if entry:
            yield "\n".join(entry)


_RESUME_CUE = re.compile(
    r"简历|(?:你|您|我)的|本人|自己的|另一个|另外一个|其他项目|其它项目|别的项目|"
    r"第\s*(?:[一二两三四五六七八九十]|\d+)\s*个项目|这个项目|那个项目", re.I)
_OTHER_PROJECT = re.compile(r"(?:另|另外)(?:一)?个(?:项目)?|其他项目|其它项目|别的项目")
_GRAD_LABEL = re.compile(r"毕业设计|毕设|毕业论文|课程设计|课设")
_ASCII_WORD = re.compile(r"[a-z][a-z0-9+#]*")
_CJK_RUN = re.compile(r"[\u3400-\u9fff]+")


def _matching_projects(question: str, entries: list[str]) -> list[str]:
    """问题点名的型号或项目名片段落在哪些项目条目里。只用于已确认的本人简历。"""
    raw = unicodedata.normalize("NFKC", question).casefold()
    words = {word for word in _ASCII_WORD.findall(raw) if len(word) >= 3 and word not in _STOP}
    grams = set()
    for run in _CJK_RUN.findall(raw):
        for width in (3, 4):
            grams.update(run[i:i + width] for i in range(len(run) - width + 1))
    if not words and not grams:
        return []
    scored = []
    for entry in entries:
        text = entry.casefold()
        score = 2.5 * sum(1 for word in words if word in text)
        score += sum(1 for gram in grams if gram in text)
        scored.append(score)
    best = max(scored, default=0)
    if best < 2:
        return []
    return [entry for entry, score in zip(entries, scored) if score >= max(2, best * .6)]


def fact_topics(text: str) -> set[str]:
    """“实习项目”按实习核对，不能仅靠普通项目经历放行。"""
    topics = {name for name, pattern in _TOPICS.items() if pattern.search(text)}
    if not topics and _PROJECT.search(text):
        topics.add("项目")
    return topics


def _employer_name(question: str) -> str:
    """提取可核对的雇主实词；疑问词、泛称与机构后缀不当作公司名。"""
    match = _EMPLOYER.search(_key(question))
    if not match:
        return ""
    name = match.group(1)
    if (_EMPLOYER_GENERIC.search(name)
            or name in _EMPLOYER_NOUNS
            or re.search(r"期间|阶段|之前|当时|一段|这段|那段|你|您|公司里", name)):
        return ""
    while True:
        trimmed = _EMPLOYER_SUFFIX.sub("", name)
        if trimmed == name or len(trimmed) < 2:
            break
        name = trimmed
    return name if len(name) >= 2 else ""


def _employer_excerpt(text: str, employer: str) -> str:
    """命中明确雇主时只保留该条目及其续行，避免同一分块里的其他实习混入。"""
    key = _key(employer)
    lines = text.splitlines()
    hits = [index for index, line in enumerate(lines) if key in _key(line)]
    if not hits:
        return ""
    parts = []
    for index in hits:
        heading = next((line.strip() for line in lines[:index]
                        if _SECTION_LINE.match(line.strip()) and "实习" in line), "")
        chunk = [heading, lines[index]] if heading else [lines[index]]
        for line in lines[index + 1:]:
            if (_SECTION_LINE.match(line.strip())
                    or (_ENTRY_START.match(line) and key not in _key(line))):
                break
            chunk.append(line)
            if sum(len(item) + 1 for item in chunk) >= 520:
                break
        parts.append("\n".join(chunk))
    return "\n".join(dict.fromkeys(parts)).strip()


def _evidence_topics(hit: "Hit", text: str, employer: str) -> set[str]:
    # 分段器把工作、实习归入同一栏目，只能按原文区分二者。
    section = "" if hit.section == "实习经历" else hit.section
    evidence = f"{hit.kind} {section} {text}"
    topics = fact_topics(evidence)
    if _PROJECT.search(evidence):
        topics.add("项目")
    if employer and employer not in _key(text):
        topics.discard("实习")
    return topics


def _features(text: str):
    """关键词供 FTS5，双字、三字及技术概念特征供有符号哈希向量。"""
    raw = unicodedata.normalize("NFKC", text).casefold()
    raw = raw.replace("c++", "cplusplus").replace("c#", "csharp").replace("tcp/ip", "tcpip")
    terms, weights = [], Counter()
    for token in _TOKEN.findall(raw):
        if token.isascii():
            if token not in _STOP:
                terms.append(token)
                weights[token] += 2.5
        else:
            for width in (2, 3):
                for pos in range(len(token) - width + 1):
                    word = token[pos:pos + width]
                    if word in _STOP:
                        continue
                    if width == 2:
                        terms.append(word)
                    weights[word] += 1 if width == 2 else .7
    seen = set(terms)
    for group in _ALIASES:
        if any(word in seen if word.isascii() else word in raw for word in group):
            weights["@" + group[0]] += 3.5
    vec = np.zeros(_DIM, dtype=np.float32)
    for key, value in weights.items():
        code = zlib.crc32(key.encode("utf-8"))
        vec[code % _DIM] += min(value, 4) * (1 if code & 0x80000000 else -1)
    norm = float(np.linalg.norm(vec))
    if norm:
        vec *= 127 / norm
    return terms, weights.keys(), np.rint(vec).astype(np.int8)


@dataclass(frozen=True)
class Hit:
    doc_id: int
    name: str
    kind: str
    section: str
    number: int
    text: str
    personal: bool
    score: float

    @property
    def source(self):
        label = self.section if self.section == self.kind else f"{self.kind} · {self.section}"
        return f"{self.name} / {label} #{self.number}"


class Library:
    def __init__(self, directory: Path):
        directory = Path(directory)
        directory.mkdir(parents=True, exist_ok=True)
        self.path = directory / "library.sqlite3"
        with self._db() as db:
            db.execute("PRAGMA journal_mode=WAL")
            db.executescript("""
            CREATE TABLE IF NOT EXISTS documents (
                id INTEGER PRIMARY KEY AUTOINCREMENT, name TEXT, kind TEXT, job TEXT,
                jobkey TEXT, body TEXT, confirmed INTEGER, personal INTEGER,
                active INTEGER DEFAULT 0, digest TEXT, updated TEXT,
                UNIQUE(kind,jobkey,digest));
            CREATE UNIQUE INDEX IF NOT EXISTS one_active ON documents(active) WHERE active=1;
            CREATE TABLE IF NOT EXISTS pieces (
                id INTEGER PRIMARY KEY, doc_id INTEGER REFERENCES documents(id) ON DELETE CASCADE,
                section TEXT, number INTEGER, text TEXT, vec BLOB);
            CREATE INDEX IF NOT EXISTS by_document ON pieces(doc_id);
            CREATE VIRTUAL TABLE IF NOT EXISTS words USING fts5(terms,detail=none);
            CREATE TRIGGER IF NOT EXISTS drop_terms AFTER DELETE ON pieces BEGIN
                DELETE FROM words WHERE rowid=old.id;
            END;
            """)

    @contextmanager
    def _db(self):
        # 每次访问使用独立连接，避免跨 Qt 工作线程共享 SQLite 游标。
        db = sqlite3.connect(self.path, timeout=12)
        db.row_factory = sqlite3.Row
        try:
            db.execute("PRAGMA foreign_keys=ON")
            db.execute("PRAGMA secure_delete=ON")
            with db:
                yield db
        finally:
            db.close()

    def list_documents(self, resume: bool) -> list[dict]:
        with self._db() as db:
            return [dict(row) for row in db.execute("""
                SELECT id,name,kind,job,confirmed,personal,active,updated,
                  (SELECT count(*) FROM pieces WHERE doc_id=d.id) AS count
                FROM documents d WHERE (kind='简历')=? ORDER BY active DESC,updated DESC,id DESC
            """, (resume,))]

    def get(self, doc_id: int) -> dict:
        with self._db() as db:
            row = db.execute("SELECT * FROM documents WHERE id=?", (doc_id,)).fetchone()
            if not row:
                raise ValueError("资料不存在，可能已被删除。")
            return dict(row)

    def current_resume(self) -> str:
        with self._db() as db:
            row = db.execute("SELECT name FROM documents WHERE active=1 AND confirmed=1 AND kind='简历'").fetchone()
            return row[0] if row else ""

    def has_facts(self, job: str = "") -> bool:
        with self._db() as db:
            visible, params = _visibility(job)
            return bool(db.execute(f"SELECT 1 FROM documents d WHERE {visible} AND d.personal=1 LIMIT 1", params).fetchone())

    def activate(self, doc_id: int | None):
        with self._db() as db:
            db.execute("UPDATE documents SET active=0 WHERE active=1")
            if doc_id is not None and not db.execute("""
                UPDATE documents SET active=1 WHERE id=? AND kind='简历' AND confirmed=1
            """, (doc_id,)).rowcount:
                raise ValueError("只能启用已确认的简历。")

    def save(self, name: str, body: str, kind: str = "技术笔记", *,
             job: str = "", confirmed: bool = False, personal: bool = False,
             doc_id: int | None = None) -> int:
        name = " ".join(name.split())
        job = "" if kind == "简历" else " ".join(job.split())
        if not name or len(name) > 100 or len(job) > 120 or kind not in (*KINDS, "简历"):
            raise ValueError("请填写名称（1~100 字）及有效类别，岗位不超过 120 字。")
        body = clean_text(body)
        if kind == "简历":
            personal = True
        elif kind in ("岗位描述", "公司介绍", "常见面试题"):
            personal = False
        digest = sha256(body.encode("utf-8")).hexdigest()
        values = (name, kind, job, _key(job), body, confirmed, personal, digest)
        with self._db() as db:
            db.execute("BEGIN IMMEDIATE")
            if kind == "简历" and db.execute("""SELECT 1 FROM documents
                    WHERE kind='简历' AND name=? COLLATE NOCASE AND id<>?""", (name, doc_id or 0)).fetchone():
                raise ValueError("已存在同名简历。请另取名称，或直接编辑已有版本。")
            if db.execute("""SELECT 1 FROM documents WHERE kind=? AND jobkey=?
                              AND digest=? AND id<>?""", (kind, _key(job), digest, doc_id or 0)).fetchone():
                raise ValueError("同一岗位和类别已存在相同正文，无需重复导入。")
            if doc_id is None:
                doc_id = db.execute("""
                    INSERT INTO documents(name,kind,job,jobkey,body,confirmed,personal,digest,updated)
                    VALUES (?,?,?,?,?,?,?,?,strftime('%Y-%m-%d %H:%M:%f','now','localtime'))
                """, values).lastrowid
            else:
                if not db.execute("""
                    UPDATE documents SET name=?,kind=?,job=?,jobkey=?,body=?,confirmed=?,personal=?,
                        digest=?,updated=strftime('%Y-%m-%d %H:%M:%f','now','localtime'),
                        active=CASE WHEN ? THEN active ELSE 0 END
                    WHERE id=? AND (kind='简历')=?
                """, (*values, confirmed, doc_id, kind == "简历")).rowcount:
                    raise ValueError("找不到对应资料，请重新选择。")
            if kind == "简历" and confirmed:
                db.execute("""UPDATE documents SET active=1
                    WHERE id=? AND NOT EXISTS(SELECT 1 FROM documents WHERE active=1)""", (doc_id,))
            self._index(db, doc_id)
            return doc_id

    @staticmethod
    def _index(db, doc_id: int):
        db.execute("DELETE FROM pieces WHERE doc_id=?", (doc_id,))
        doc = db.execute("SELECT * FROM documents WHERE id=?", (doc_id,)).fetchone()
        if not doc or not doc["confirmed"]:
            return 0
        groups = sections(doc["body"]) if doc["kind"] == "简历" else [(doc["kind"], doc["body"])]
        number = 0
        indexed = set()
        for heading, part in groups:
            first_line = part.splitlines()[0].strip() if part.splitlines() else ""
            for index, text in enumerate(chunks(part)):
                if index > 0 and heading == "实习经历" and "实习" in first_line and "实习" not in text[:60]:
                    text = "实习经历\n" + text
                if text in indexed:
                    continue
                indexed.add(text)
                number += 1
                terms, _, vec = _features(f"{doc['name']} {heading} {text}")
                piece = db.execute("""INSERT INTO pieces(doc_id,section,number,text,vec)
                    VALUES (?,?,?,?,?)""", (doc_id, heading, number, text, vec.tobytes())).lastrowid
                db.execute("INSERT INTO words(rowid,terms) VALUES(?,?)", (piece, " ".join(terms)))
        return number

    def reindex(self, doc_id: int) -> int:
        with self._db() as db:
            return self._index(db, doc_id)

    def delete(self, doc_id: int):
        with self._db() as db:
            db.execute("DELETE FROM documents WHERE id=?", (doc_id,))

    def search(self, question: str, job: str = "", limit: int = 6, *, resume_name=None, personal_only=False, document_ids=None) -> list[Hit]:
        """只检索已确认且岗位匹配的资料。关键词与概念向量各自可独立命中。"""
        terms, keys, vector = _features(question[:1800])
        if not keys or limit <= 0:
            return []
        # FTS5 表使用 detail=none，不支持多词元短语查询；unicode61 会把下划线当分隔符，
        # 含下划线的标识符（如 g_N、x_1）只保留给哈希向量路径，不拼进 MATCH 短语。
        fts_terms = [term for term in dict.fromkeys(terms) if "_" not in term][:120]
        expr = " OR ".join(f'"{term}"' for term in fts_terms)
        query = vector.astype(np.float32) / 127
        visible, params = _visibility(job, resume_name)
        if personal_only:
            visible += " AND d.personal=1"
        if document_ids is not None:
            if not document_ids:
                return []
            visible += " AND d.id IN (" + ",".join("?" for _ in document_ids) + ")"
            params += tuple(document_ids)
        with self._db() as db:
            db.execute("BEGIN")
            keyword = dict(db.execute(f"""
                SELECT w.rowid, -bm25(words) FROM words w JOIN pieces p ON w.rowid=p.id
                JOIN documents d ON d.id=p.doc_id WHERE {visible} AND words MATCH ?
                ORDER BY rank LIMIT 150""", (*params, expr))) if expr else {}
            best = max(keyword.values(), default=1)
            cursor = db.execute(f"""
                SELECT p.id,p.vec,d.personal,d.jobkey,d.active FROM pieces p
                JOIN documents d ON d.id=p.doc_id WHERE {visible}""", params)
            ranked = []
            while batch := cursor.fetchmany(256):
                matrix = np.frombuffer(b"".join(row[1] for row in batch), dtype=np.int8)
                similarity = np.einsum("ij,j->i", matrix.reshape(-1, _DIM), query) / 127
                for (pid, _, personal, role, active), cosine in zip(batch, similarity):
                    if pid not in keyword and cosine < .055:
                        continue
                    weight = 1 + .2 * personal + .1 * active + .1 * bool(role)
                    score = (.48 * keyword.get(pid, 0) / best + .52 * max(float(cosine), 0)) * weight
                    ranked.append((score, pid))
            matches = []
            seen = set()
            for score, pid in sorted(ranked, reverse=True):
                row = db.execute("""SELECT p.doc_id,d.name,d.kind,p.section,p.number,p.text,d.personal
                    FROM pieces p JOIN documents d ON d.id=p.doc_id WHERE p.id=?""", (pid,)).fetchone()
                hit = Hit(*row, score)
                if hit.text in seen:
                    continue
                # 向量单路命中时复核概念或词项交集，避免把哈希碰撞误作个人事实。
                if pid not in keyword and not keys & _features(f"{hit.name} {hit.section} {hit.text}")[1]:
                    continue
                matches.append(hit)
                seen.add(hit.text)
                if len(matches) >= limit:
                    break
            return matches

    def _resume_row(self, resume_name=None):
        with self._db() as db:
            if resume_name is None:
                return db.execute(
                    "SELECT name,body FROM documents WHERE active=1 AND confirmed=1 AND kind='简历'"
                ).fetchone()
            return db.execute(
                "SELECT name,body FROM documents WHERE name=? AND confirmed=1 AND kind='简历'",
                (resume_name,),
            ).fetchone()

    def role_materials(self, company, job):
        """限定到已确认的非个人说明。通用检索没有公司字段，不能混入这组笔记。"""
        if not _key(company) or not _key(job):
            return []
        with self._db() as db:
            return [(name, body) for name, body in db.execute(
                "SELECT name,substr(body,1,4096) FROM documents WHERE confirmed=1 AND personal=0 "
                "AND kind IN ('公司介绍','技术笔记','常见面试题','岗位描述') "
                "AND jobkey=? AND name LIKE '岗位练习｜%｜%' ORDER BY id", (_key(job),))
                if _key(name.split('｜', 2)[1]) == _key(company)]

    def project_materials(self, resume_name, job):
        """按当前确认简历的项目标题分组。不从别的简历或通用笔记推断身份。"""
        row = self._resume_row(resume_name) if resume_name else None
        if not row:
            return []
        entries = list(ordered_projects(row["body"]))
        keys = [sha256(e.splitlines()[0].strip().encode()).hexdigest()[:16] for e in entries]
        with self._db() as db:
            rows = db.execute(
                "SELECT name,substr(body,1,4096) FROM documents WHERE confirmed=1 AND personal=0 "
                "AND kind='技术笔记' AND name LIKE '工程练习｜%｜%' AND jobkey IN ('',?) ORDER BY id",
                (_key(job),)).fetchall()
        return [(i+1, e, [(name, body) for name, body in rows if name.split('｜')[1] == key])
                for i, (e, key) in enumerate(zip(entries, keys)) if keys.count(key) == 1]

    def project_card(self, resume_name, topic, job):
        """以本场已确认简历中的唯一毕业设计条目定位已核读的技术参考。"""
        if not topic or not resume_name:
            return None
        row = self._resume_row(resume_name)
        entries = [e for e in ordered_projects(row["body"]) if re.search(
            r"毕业设计|毕业论文|毕设", e.splitlines()[0])] if row else []
        if len(entries) != 1:
            return None
        title = entries[0].splitlines()[0].strip()
        key = sha256(title.encode("utf8")).hexdigest()[:16]
        lookup_topic = "项目介绍" if topic == "逐行比对" else topic
        with self._db() as db:
            row = db.execute("SELECT name,body FROM documents WHERE confirmed=1 AND personal=0 "
                             "AND kind='技术笔记' AND name=? AND jobkey IN ('',?) "
                             "ORDER BY (jobkey<>'') DESC LIMIT 1",
                             (f"工程核读 {key} · {lookup_topic}", _key(job))).fetchone()
        if row:
            answer, sep, source = row["body"].partition("\n依据：")
            if topic == "逐行比对":
                if not all(x in answer for x in ("逐行比对", "参考结果", "串口导出")):
                    return None
                answer = "这里逐行核对的是板端串口导出的结果与参考结果，目的是发现第一处偏差，定位数据链上的问题。" + "进一步我会记录首个不一致的行号、字段、参考值和实测值，再补不同长度与边界输入。这些是可追加的验证步骤。"
            if sep and source.strip():
                return answer.strip(), "【工程核读 · " + topic + "】\n" + source.strip()
        return None

    def _named_projects(self, question: str, resume_name=None):
        """问题点名了简历里的某个项目（型号/名称），或明确问“另一个项目”时，直接定位条目。"""
        if not _RESUME_CUE.search(question):
            return None
        # 只有问题确实在谈“简历里的某个项目/材料”时才走条目直取；
        # “你的 FPGA 系统时钟用了多少”这类项目细节应继续检索完整毕设资料，
        # 不能被简历里的简短项目摘要截断。
        if not (_OTHER_PROJECT.search(question) or re.search(
                r"项目|课设|课程设计|毕业设计|毕设|简历|作品|比赛|竞赛|论文|哪个|哪一个", question)):
            return None
        row = self._resume_row(resume_name)
        if not row:
            return None
        entries = list(ordered_projects(row["body"]))
        matched = _matching_projects(question, entries)
        if not matched and _OTHER_PROJECT.search(question):
            # “另一个项目”指排除已注明毕业设计/课程设计的那个条目后的其余项目；对不上就不猜。
            labels = [_GRAD_LABEL.search(entry.splitlines()[0]) for entry in entries]
            rest = [entry for entry, label in zip(entries, labels) if not label]
            if sum(bool(label) for label in labels) == 1 and rest:
                matched = rest
        if not matched:
            return None
        return row["name"], matched

    def _profile(self, job: str, resume_name=None):
        visible, params = _visibility(job, resume_name)
        # 自我介绍通常没有能直接命中简历正文的词，分栏各取首段，避免长项目挤掉教育经历。
        with self._db() as db:
            rows = db.execute(f"""
                SELECT p.doc_id,d.name,d.kind,p.section,p.number,p.text,d.personal
                FROM pieces p JOIN documents d ON d.id=p.doc_id
                WHERE {visible} AND d.personal=1
                ORDER BY (d.kind='自我介绍') DESC,d.active DESC,p.number
            """, params)
            seen = set()
            projects = 0
            for row in rows:
                # 项目条目本来就会跨块；只取每栏首段会把后面的项目整段丢掉。最多保留 8 块，
                # 总长度仍由统一的 1600 字预算截断。
                if row["kind"] == "简历" and row["section"] == "项目经历" and projects < 8:
                    projects += 1
                    seen.add(row["section"])
                    yield Hit(*row, 0.)
                    continue
                if row["section"] not in seen:
                    seen.add(row["section"])
                    yield Hit(*row, 0.)
                if len(seen) >= 8:
                    break

    def _overview(self, question: str, job: str, resume_name=None) -> list[Hit]:
        """本人资料的整体介绍优先召回已确认文档的定位首段，而不是词面碰巧命中的零散段落。"""
        visible, params = _visibility(job, resume_name)
        if not _OVERVIEW.fullmatch(question.strip()):
            return []
        with self._db() as db:
            docs = db.execute(f"""
                SELECT d.id,d.name,d.kind FROM documents d
                WHERE {visible} AND d.personal=1 AND d.kind<>'简历'""", params).fetchall()
            ranked = []
            for doc in docs:
                name = doc["name"] or ""
                named = bool(_TOPIC_ALIASES.search(name))
                if not (named or _TOPIC_ALIASES.search(doc["kind"] or "")):
                    continue
                rank = (int(named),
                        len(_OVERVIEW_POSITIVE.findall(name)) - len(_OVERVIEW_NEGATIVE.findall(name)),
                        -doc["id"])
                row = db.execute("""
                    SELECT p.doc_id,d.name,d.kind,p.section,p.number,p.text,d.personal
                    FROM pieces p JOIN documents d ON d.id=p.doc_id
                    WHERE p.doc_id=? AND p.number=1""", (doc["id"],)).fetchone()
                if row:
                    ranked.append((rank, Hit(*row, 1.0)))
            ranked.sort(key=lambda item: item[0], reverse=True)
            leads = [hit for _, hit in ranked[:2]]
            # 当前启用简历内标为毕业设计/课程设计的项目，作为与正式文档并列的精简事实。
            resume = db.execute(f"""
                SELECT p.doc_id,d.name,d.kind,p.section,p.number,p.text,d.personal
                FROM pieces p JOIN documents d ON d.id=p.doc_id
                WHERE {visible} AND d.personal=1 AND d.kind='简历'
                  AND p.section='项目经历' ORDER BY p.number""", params)
            leads += [Hit(*row, .9) for row in resume if _TOPIC_ALIASES.search(row["text"])][:1]
            leads += [hit for _, hit in ranked[2:]]
            # 资料很少时继续取首个文档的定位续段，避免只给一行标题。
            if len(leads) < 3 and ranked:
                top = ranked[0][1]
                for number in (2, 3):
                    if len(leads) >= 3:
                        break
                    row = db.execute("""
                        SELECT p.doc_id,d.name,d.kind,p.section,p.number,p.text,d.personal
                        FROM pieces p JOIN documents d ON d.id=p.doc_id
                        WHERE p.doc_id=? AND p.number=?""", (top.doc_id, number)).fetchone()
                    if row:
                        leads.append(Hit(*row, .8))
            return leads

    def context(self, question: str, job: str = "") -> str:
        return self.grounded_context(question, job)[0]

    def _project_context(self, question, job, header, entries, limit):
        # 只把明确点名同一项目的已确认个人文档作为附件；不能靠“项目/设计”等泛词关联。
        def clean(value):
            return value.replace("【", "[").replace("】", "]")
        body = clean("\n\n".join(entries))
        summary = f"【本人已确认 · {clean(header)}】\n"
        if len(entries) != 1 or limit < 2:
            return summary + body[:1450], True
        title = re.split(r"\d{4}[./年-]|[|｜]", entries[0].splitlines()[0])[0].strip()
        title = re.sub(r"^项目(?:名称|[一二三四五六七八九十0-9]+)[：:、]\s*", "", title)
        with self._db() as db:
            docs = db.execute("SELECT id,name,substr(body,1,1000) AS lead FROM documents "
                              "WHERE confirmed=1 AND personal=1 AND kind IN ('毕业设计','项目报告','技术笔记') "
                              "AND jobkey IN ('',?)", (_key(job),))
            # 名称必须包含项目标题，或本身是标题中具体命名的一部分。
            ids = [doc["id"] for doc in docs if self._same_project(title, doc["name"], doc["lead"])]
        hits = self.search(question + " " + title, job, limit=min(3,limit-1), document_ids=ids)
        if not hits:
            return summary + body[:1450], True
        hits.sort(key=lambda hit: -_answer_focus(question, hit.text))
        lines = [summary + body[:560]]
        for hit in hits:
            lines.append(f"【本人已确认 · {clean(hit.source)}】\n" + clean(hit.text)[:500])
        return "\n".join(lines)[:1600], True

    @staticmethod
    def _same_project(title, name, lead):
        # 项目名中的专名和资料标题对应，排除只有类别、平台或文档体裁相同的情况。
        def parts(text):
            return [part for part in re.split(
                r"毕业设计|毕业论文|课程设计|基于|项目|工程|面试|资料|说明|报告|总结|文档|设计与实现|设计|实现|[\W_]+",
                text.casefold()) if len(part) >= 4 and part not in {"stm32","fpga","freertos","readme"}]
        title, name = title.casefold(), name.casefold()
        identifiers = set(re.findall(r"[a-z][a-z0-9-]{2,}", title))
        if len(identifiers.intersection(re.findall(r"[a-z][a-z0-9-]{2,}", name))) >= 2:
            return True
        for part in parts(title):
            if part in name or (len(part) >= 6 and part in lead.casefold()):
                return True
        return any(part in title for part in parts(name))

    def grounded_context(self, question: str, job: str = "", *, for_mock=False, limit=6, resume_name=None,
                         confirmed_only=False, rerank_personal=False) -> tuple[str, bool]:
        """信任状态来源于本地记录，不能由正文中伪造的标记决定。"""
        limit=max(1,min(10,limit))
        ordinal = PROJECT_NUMBER.search(question)
        if ordinal and not for_mock:
            token = ordinal.group(1).replace("两","二")
            number = int(token) if token.isascii() else "一二三四五六七八九十".index(token)+1
            with self._db() as db:
                if resume_name is None:
                    row = db.execute("SELECT body FROM documents WHERE active=1 AND confirmed=1 AND kind='简历'").fetchone()
                else:
                    row = db.execute("SELECT body FROM documents WHERE name=? AND confirmed=1 AND kind='简历'", (resume_name,)).fetchone()
            entries = list(ordered_projects(row["body"])) if row else []
            if number > len(entries):
                return "简历项目顺序无法确认。", False
            return self._project_context(question, job, f"面试简历 / 项目经历 #{number}", [entries[number-1]], limit)
        pool = max(limit, 24) if (confirmed_only or rerank_personal) else limit
        search_question = _expand_personal_query(question) if (confirmed_only or rerank_personal) else question
        hits = self.search(search_question, job, limit=pool, resume_name=resume_name, personal_only=confirmed_only)
        if rerank_personal and hits:
            indexed = list(enumerate(hits))
            indexed.sort(key=lambda item: (-_answer_focus(question, item[1].text), item[0]))
            hits = [hit for _, hit in indexed]
        if confirmed_only:
            hits = [hit for hit in hits if hit.personal]
        overview = self._overview(question, job, resume_name) if not for_mock else []
        if overview:
            seen = {hit.text for hit in overview}
            hits = overview + [hit for hit in hits if hit.text not in seen]
        # 整份“我的毕业设计”概览已经由 _overview 定位，不再被简历条目的点名直取覆盖。
        named = self._named_projects(question, resume_name) if (not for_mock and not overview) else None
        if named:
            name, entries = named
            return self._project_context(question, job, f"{name} / 简历 · 项目经历", entries, limit)
        # 模拟面试用岗位和上一题作答检索，不将它们当成用户本轮声称的个人经历。
        required = set() if for_mock else fact_topics(question)
        employer = _employer_name(question) if "实习" in required else ""
        if not question.strip() or (_PROFILE.search(question) and not required):
            profile = list(self._profile(job, resume_name))
            seen = {hit.text for hit in profile}
            hits = profile + [hit for hit in hits if hit.text not in seen]
        if required:
            hits = [hit for hit in hits if not hit.personal or
                    required.intersection(_evidence_topics(hit, hit.text, employer))]
            # 口语提问有时只命中参考笔记。从当前岗位可见的已确认资料补回对应栏目。
            personal = [hit for hit in hits if hit.personal]
            seen = {hit.text for hit in personal}
            for hit in self._profile(job, resume_name):
                if hit.text not in seen and required.intersection(_evidence_topics(hit, hit.text, employer)):
                    personal.append(hit)
                    seen.add(hit.text)
            hits = personal + [hit for hit in hits if not hit.personal]
        if not hits:
            return "没有命中已确认的相关资料。涉及个人事实时请明确说明资料不足。", False
        lines = []
        has_facts = False
        covered = set()
        prepared = []
        for hit in hits[:limit]:
            display = hit.text
            if hit.personal and employer and "实习" in required:
                display = _employer_excerpt(hit.text, employer)
                if not display:
                    continue
            prepared.append((hit, display))
        if not prepared:
            return "没有命中已确认的相关资料。涉及个人事实时请明确说明资料不足。", False
        if not any(hit.personal for hit, _ in prepared):
            lines.append("未命中个人经历。下列参考资料不能当成本人经历。")
        for hit, display in prepared:
            label = "本人已确认" if hit.personal else "仅供参考"
            # 引用标记单独生成，正文和资料名中的括号与之区分。
            source = hit.source.replace("【", "[").replace("】", "]")
            text = display.replace("【", "[").replace("】", "]")
            header = f"【{label} · {source}】\n"
            line = header + text
            remain = 1600 - sum(len(s) + 1 for s in lines)
            if remain < max(100, len(header) + 25):
                break
            rendered = line if len(line) <= remain else line[:remain - 1] + "…"
            lines.append(rendered)
            has_facts |= bool(hit.personal)
            if hit.personal and required:
                covered.update(_evidence_topics(hit, rendered[len(header):], employer))
        return "\n".join(lines), has_facts and required.issubset(covered)
