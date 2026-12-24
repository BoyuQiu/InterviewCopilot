"""只读本地文档提取。保留原文，分段结果仅用于预览与索引。"""

import re
from pathlib import Path
from threading import Lock
from zipfile import ZipFile, BadZipFile
import unicodedata


MAX_CHARS = 1_000_000
_PDF_LOCK = Lock()
FILTER = "资料文件 (*.pdf *.docx *.txt *.md *.markdown)"
SECTIONS = {
    "基本信息": "基本信息|个人信息|个人简介|个人资料|基本资料|个人概况|求职意向|联系方式|自我评价|自我介绍|简历|个人简历|profile|summary|contact|personal information|objective",
    "教育经历": "教育经历|教育背景|学历信息|教育信息|学历背景|学习经历|主修课程|education|academic background",
    "专业技能": "专业技能|技术技能|专业知识|技能特长|技能清单|技能证书|技能|专业能力|技术栈|技术能力|个人技能|skills|technical skills|core competencies",
    "课程设计": "课程设计|课设经历|课程项目|课程实践|毕业设计|课程作业|course design|course projects|coursework",
    "项目经历": "项目经历|项目经验|技术项目|项目实践|科研经历|科研项目|项目介绍|个人项目|重点项目|实战项目|实践项目|projects|project experience|research experience",
    "实习经历": "实习经历|实习经验|工作经历|工作经验|实习实践|实习|internship|internships|internship experience|work experience|professional experience|employment|experience",
    "竞赛经历": "竞赛经历|竞赛经验|比赛经历|竞赛项目|学科竞赛|competitions|competition experience",
    "荣誉奖项": "荣誉奖项|获奖经历|奖励荣誉|获奖情况|个人荣誉|荣誉证书|奖项荣誉|奖项|所获荣誉|荣誉奖励|awards|honors|honors and awards|honours and awards",
    "校园经历": "校园经历|校园实践|社会实践|在校经历|社团经历|校园活动|志愿服务|社会经历|campus experience|extracurricular activities|volunteering|activities",
}
_NAMES = {token.replace(" ", ""): section for section, names in SECTIONS.items()
          for token in names.split("|")}
_PREFIX = re.compile(r"^(?:[•●★\-*#>【\[\s]+|[一二三四五六七八九十0-9]+[、.）)\s]+)*")
# 这些词既可能单独成栏，也常作为项目/实习条目里的字段名（如“技术栈  FPGA、FreeRTOS”）。
# 带后续内容时按字段处理，否则会把一个项目拆成两栏，后面的项目被错归到别的栏目。
_INLINE_FIELD = {
    "技术栈", "技能", "项目介绍", "主修课程", "毕业设计", "课程设计", "课程作业",
    "课程实践", "课程项目", "课设经历", "奖项", "实习", "自我评价", "自我介绍",
    "个人简介",
}
_DECOR = re.compile(r"[\s*#_：:】\]）)（(【\[—–\-·|/]+")


def clean_text(text: str) -> str:
    if len(text) > MAX_CHARS:
        raise ValueError("内容超过 100 万字，请分篇导入。")
    if "\x00" in text:
        raise ValueError("文件包含二进制数据，请另存为 UTF-8 文本后重试。")
    text = text.replace("\r\n", "\n").replace("\r", "\n").strip()
    if not text:
        raise ValueError("没有提取到文字。扫描件请先做 OCR，再导入文本。")
    return text


def _word(path: Path) -> str:
    from docx import Document
    from docx.table import Table

    with ZipFile(path) as archive:
        if sum(info.file_size for info in archive.infolist()) > 128 * 1024**2:
            raise ValueError("Word 文件解压后超过 128 MB，请移除内嵌资源。")
    doc = Document(str(path))
    lines = []

    def read_container(container):
        for item in container.iter_inner_content():
            if isinstance(item, Table):
                # 同一行的合并单元格可能被 python-docx 重复返回。
                for row in item.rows:
                    seen = set()
                    for cell in row.cells:
                        if cell._tc not in seen:
                            seen.add(cell._tc)
                            read_container(cell)
            elif item.text.strip():
                lines.append(item.text)

    read_container(doc)
    return "\n".join(lines)


def _pdf(path: Path) -> str:
    import pymupdf
    # PyMuPDF 不支持多个线程同时读取文档。
    with _PDF_LOCK, pymupdf.open(path) as document:
        if document.needs_pass:
            raise ValueError("PDF 受密码保护，请导入可读取的副本。")
        if len(document) > 500:
            raise ValueError("PDF 超过 500 页，请分册导入。")
        pages = []
        size = 0
        for page in document:
            text = page.get_text("text", sort=True)
            size += len(text)
            if size > MAX_CHARS:
                raise ValueError("内容超过 100 万字，请分篇导入。")
            pages.append(text)
    return "\n\n".join(pages)


def _plain(path: Path) -> str:
    data = path.read_bytes()
    encodings = ("utf-16",) if data[:2] in {b"\xff\xfe", b"\xfe\xff"} else ("utf-8-sig", "gb18030")
    for encoding in encodings:
        try:
            return data.decode(encoding)
        except UnicodeError:
            continue
    raise ValueError("无法识别文本编码，请另存为 UTF-8。")


def read_document(path: Path | str) -> str:
    path = Path(path)
    if path.stat().st_size > 50 * 1024**2:
        raise ValueError("文件超过 50 MB，请先拆分或压缩。")
    reader = {".txt": _plain, ".md": _plain, ".markdown": _plain, ".docx": _word,
              ".pdf": _pdf}.get(path.suffix.lower())
    if not reader:
        raise ValueError("仅支持 PDF、DOCX、TXT 和 Markdown。")
    try:
        return clean_text(reader(path))
    except (ValueError, OSError):
        raise
    except (BadZipFile, KeyError, RuntimeError) as exc:
        raise ValueError("文件已损坏或受保护，请重新导出。") from exc


def _heading(line: str, current: str = "") -> str | None:
    raw = _PREFIX.sub("", unicodedata.normalize("NFKC", line[:64]).casefold())
    compact = re.sub(r"[\s*#_]", "", raw)
    key = re.split(r"[:】\]|/·—-]", compact, 1)[0]
    head = key if key in _NAMES else ""
    if not head:
        # 识别「专业技能  C++ / FPGA」这类标题与内容同一行的表格。
        words = raw.split()
        for i in range(min(4, len(words)), 0, -1):
            prefix = "".join(words[:i]).strip("*_#")
            if prefix in _NAMES:
                head = prefix
                break
    if not head:
        return None
    if head in _INLINE_FIELD and _DECOR.sub("", raw) != head:
        # “技术栈 FPGA…”这类条目内字段在项目/实习等条目上下文中是正文；
        # 但顶层的“实习：某公司”不能因此丢掉栏目标题、把职责继续归到上一栏。
        if current in ("项目经历", "实习经历", "竞赛经历", "校园经历"):
            return None
    return _NAMES[head]


def sections(text: str) -> list[tuple[str, str]]:
    """标题识别保守分段，未识别内容随所在段落原样保留。"""
    result = []
    label, block = "基本信息", []
    for line in text.splitlines():
        heading = _heading(line, label)
        if heading and heading != label:
            if paragraph := "\n".join(block).strip():
                result.append((label, paragraph))
            block, label = [], heading
        block.append(line)
    if paragraph := "\n".join(block).strip():
        result.append((label, paragraph))
    return result


def chunks(text: str, size: int = 380, overlap: int = 45):
    """优先在句末或行末截断，有限重叠保留跨段内容。"""
    if not 0 <= overlap < size // 2:
        raise ValueError("分块重叠必须小于块长的一半。")
    start = 0
    while start < len(text):
        end = min(len(text), start + size)
        if end < len(text):
            boundary = max(text.rfind(stop, start + size // 2, end)
                           for stop in "\n。；！？.!?")
            if boundary >= 0:
                end = boundary + 1
        if part := text[start:end].strip():
            yield part
        if end == len(text):
            break
        start = end - overlap
