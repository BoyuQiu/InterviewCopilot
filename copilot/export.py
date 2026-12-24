from html import escape
from .storage import elapsed


def sections(s):
    yield 1, s.title
    if s.record_name:
        yield 0, "原记录　" + " · ".join(filter(None, (s.company, s.job)))
    yield 0, f"{s.date}    |    {s.mode}    |    {elapsed(s.seconds)}    |    简历：{s.resume or '未选用'}"
    yield 0, "场景："+s.scene
    if s.jd:
        yield 2, "岗位描述"
        yield 0, s.jd
    for i, t in enumerate(s.turns, 1):
        yield 2, f"{i}. {t['q']}    {t['at']}"
        if t.get("origin"):
            yield 0,"题目来源："+t["origin"]
        if t.get("auto_skipped") and not t.get("short"):
            yield 3, "暂缓自动回答的原因"
            yield 0, t["auto_skipped"]
        for key, label in (("answer","我的回答"),("short","核心提示与简答"),("detail","完整回答"),
                           ("more","延伸与追问"),("extra","补充回答"),
                           ("model","推理来源"),("source","资料依据")):
            # 旧会话没有分层依据，才显示通用字段。新版的通用字段只是最后一次的副本。
            if key in ("model","source") and t.get("provenance"):
                continue
            if t.get(key):
                yield 3, label
                yield 0, t[key]
        for layer,meta in t.get("provenance",{}).items():
            yield 3, {"short":"简答","detail":"完整回答","more":"延伸","extra":"补充"}.get(layer,layer)+"的依据"
            yield 0,meta["model"]+"\n"+meta["source"]
    for label, content in [("我的备注",s.notes),("薄弱知识点",s.weak),("面试复盘",s.review)]:
        if content:
            yield 2, label
            yield 0, content
    if s.transcript:
        yield 2, "转写记录"
        for r in s.transcript:
            yield 0, "{}  {}    {}".format(r["at"], "我" if r["who"]=="mic" else "对方",r["text"])


def markdown(s):
    return "\n\n".join(("#"*level+" " if level else "")+text for level, text in sections(s))


def export(s, path):
    fmt = path.suffix.lower()
    if fmt == ".md":
        path.write_text(markdown(s), encoding="utf-8")
    elif fmt == ".docx":
        from docx import Document
        from docx.oxml.ns import qn
        from docx.shared import Pt
        doc = Document()
        for style in ["Normal","Heading 1","Heading 2","Heading 3"]:
            st = doc.styles[style]
            st.font.name = "Microsoft YaHei"
            st._element.rPr.rFonts.set(qn("w:eastAsia"), "微软雅黑")
        doc.styles["Normal"].font.size = Pt(11)
        for level,text in sections(s):
            if level:
                doc.add_heading(text, level)
            else:
                doc.add_paragraph(text)
        doc.save(str(path))
    elif fmt == ".pdf":
        from PySide6.QtGui import QTextDocument, QPageSize, QPdfWriter
        from PySide6.QtCore import QMarginsF
        writer = QPdfWriter(str(path))
        writer.setResolution(96)
        writer.setPageSize(QPageSize(QPageSize.A4))
        writer.setPageMargins(QMarginsF(17,17,17,17))
        doc = QTextDocument()
        doc.setDefaultStyleSheet("""body{font-family:'Microsoft YaHei';font-size:11pt;color:#22283a}
              h1,h2,h3{color:#313e94;page-break-after:avoid} h3{font-size:11pt} p{line-height:145%}""")
        html = ""
        for level,text in sections(s):
            tag = "h"+str(level) if level else "p"
            html += f"<{tag}>"+escape(text).replace("\n","<br>")+f"</{tag}>"
        doc.setHtml("<body>"+html+"</body>")
        doc.print_(writer)
        del writer
        if not path.exists() or not path.stat().st_size:
            raise OSError("无法写入 PDF")
    else:
        raise ValueError("请选择 Markdown、PDF 或 Word")
