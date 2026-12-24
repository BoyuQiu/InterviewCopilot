"""对有明确证据的窄问题提取原文，避免补写无关的第二个事实。"""
import json
import re

from .documents import sections
from .voice_draft import Draft


def exact_resume(library, session, i, q):
    if not session.resume or not hasattr(library, "_resume_row"):
        return None
    english = re.search(r"英语.{0,8}级|四六级|CET-?[46]",q,re.I)
    graduate = re.search(r"什么时[候间].{0,3}毕业|哪年毕业|哪一年毕业|几月份毕业",q)
    courses = re.search(r"(?:修|学|专业|主修).{0,6}(?:什么|哪些|哪几).{0,4}课程",q)
    contest = re.search(r"(?:比赛|竞赛).{0,12}(?:做什么|考什么|任务|内容)",q)
    work = (re.search(r"实习",q) and re.search("做什么|什么样|做的|工作内容|选型|什么工作",q)
            and not re.search("学校|自己找|为什么|竞赛|如何|怎么|能力|项目|收获|联系",q))
    circuits = re.search("数电|模电|模拟电路|数字电路",q) and re.search("学过|接触过|熟悉",q)
    if not (english or graduate or courses or contest or work or circuits):
        return None
    row = library._resume_row(session.resume)
    if not row:
        return None
    topic = "实习经历" if work else ("专业技能" if circuits else "教育经历")
    entries = [z for name,z in sections(row["body"]) if name==topic or (english and name=="专业技能")]
    lines = "\n".join(entries).splitlines()
    def grounded(answer, proof):
        return Draft("简历核对 · "+topic, answer, f"【{row['name']} · {topic}】\n{proof}")
    if circuits:
        line=next((l for l in lines if re.search(r"熟悉.{0,8}(?:模拟电路|数字电路)",l)
                   and not re.search("不熟|没有|未学",l)), "")
        if line:
            return grounded("我"+re.sub(r"^.*?熟悉","熟悉",line.split("；")[0])+"。我可以按您关心的知识点举例说明。",line)
    if english and not re.search(r"分数|几分|多少分|成绩|口语|没过|未过|准备|考试时间|哪一年",q):
        exams = re.findall(r"(?:大学)?英语[四六]级(?:（CET-?[46]）)?|CET-?[46]",
                           "\n".join(l for l in lines if not re.search(r"未过|未通过|准备|报考|计划|备考|没过|目标",l)),re.I)
        if exams and re.search("资格|证书|通过|已过", "\n".join(l for l in lines if exams[0] in l)):
            return grounded("我通过了"+"、".join(dict.fromkeys(exams))+"。","、".join(exams))
    if graduate and not re.search("研究生|博士|高中|本科入学|硕士",q):
        spans = re.findall(r"20\d\d[./年-]\d{1,2}月?\s*[–—~至-]\s*(20\d\d)[./年-](\d{1,2})", "\n".join(lines))
        if len(spans)==1 and 1<=int(spans[0][1])<=12:
            year,month=spans[0]
            date=f"{year}年{int(month)}月"
            return grounded(f"我这段学业的毕业时间是{date}。",date)
    if courses:
        course = next((re.sub(r"^\s*(?:相关|主修|专业|主要)课程[\s：:]+", "", l).strip(" 。")
                       for l in lines if re.match(r"^\s*(?:相关|主修|专业|主要)课程[\s：:]", l)), "")
        if course and len(course)<155:
            return grounded("我主要学过"+course+"。",course)
    if contest:
        award = next((l for l in lines if re.search("竞赛获奖|比赛经历",l)),"")
        groups = re.findall(r"[\u4e00-\u9fffA-Za-z0-9]{1,9}杯[^，。、；\s]{1,9}?组",award)
        if groups:
            names = list(dict.fromkeys(re.sub(r"^第.+?届","",g) for g in groups))
            return grounded("我参加过"+"、".join(names)+"。这类硬件题需要把题目要求转成板上能运行的功能。您想先听哪一组？",award)
    if work and len(entries)==1:
        points = [l.strip() for l in lines if re.match(r"^\s*(模块选型|调试测试|工作内容|主要工作|实习内容)\s+",l)]
        if points:
            detail = [re.split(r"\s+",p,maxsplit=1)[1] for p in points]
            if i and "实习" in session.turns[i-1]["q"] and len(points)>1:
                answer = "再具体一点，我"+detail[-1]
            elif "选型" in q and len(points)>1:
                answer = "除了选型，我还"+detail[-1]
            else:
                answer = "我在实习中"+"".join(detail)
            return grounded(answer, "\n".join(points))
    return None


def focused_card(card, topic, session, i, q):
    """已有核读材料在连续追问中只选新增槽位。数值与型号均从材料取。"""
    if not card or i<1:
        return card
    body, proof = card
    if not any(t.get("short","")==body or (proof and t.get("source","")==proof)
               for t in session.turns[max(0,i-18):i]):
        return card
    clauses = [x for x in re.split(r"[。；]",body) if x]
    if topic=="锁相环" and "FCLK" in body and re.search("输入|输出",q):
        clauses = [clauses[-1],clauses[0]]
    elif topic=="器件资源" and "LUT" in body:
        clauses = clauses[:1]
    elif topic=="模块分工" and re.search("写|语言",q):
        segment = next((x for x in clauses[0].split("，") if re.search("RTL|Verilog|VHDL",x,re.I)), "")
        clauses = [segment] if len(segment)>8 else [clauses[0]]
    elif topic=="接口带宽" and len(clauses)>1:
        clauses = [x for x in clauses if re.search("测|耗时|带宽",x)]
    elif topic=="时钟来源" and "DDR" in q.upper():
        clauses = [clauses[-1],clauses[0]]
    elif topic=="硬件工作":
        clauses = clauses[:1]
    else:
        return card
    answer = "。".join(clauses).strip()
    return (answer+"。",proof) if len(answer)>7 else card


def spoken_only(value, question):
    """去除口述开头逐字回显的问题，保留界面单独展示的关键词行。"""
    # 小模型偶尔自作主张把口述答案套在 JSON 中，仅拆出已知的回答结构。
    # 不解析题目中的数据，不把任意字典、程序结果或内层指令当成回答。
    text = value.strip()
    fenced = re.fullmatch(r"```(?:json)?\s*(\{.*\})\s*```", text, re.S | re.I)
    if fenced:
        text = fenced[1]
    if text.startswith("{") and text.endswith("}") and not re.search(r"JSON|字典格式", question, re.I):
        try:
            obj = json.loads(text)
        except (ValueError, RecursionError):
            obj = None
        if (isinstance(obj, dict) and set(obj) <= {"关键词", "简答", "回答", "答案", "问题", "结论", "原因", "依据"}
                and ("问题" not in obj or obj["问题"] == question)
                and len(set(obj) & {"简答", "回答", "答案", "结论"}) == 1):
            answer = obj.get("简答") or obj.get("回答") or obj.get("答案") or obj.get("结论")
            if isinstance(answer, str) and answer.strip():
                for field in ("原因", "依据"):
                    if isinstance(obj.get(field), str) and obj[field].strip() and obj[field] not in answer:
                        answer = answer.rstrip("。 ") + "。" + obj[field].strip()
            if isinstance(answer, str) and answer.strip():
                value = answer.strip()
    head, sep, rest = value.strip().partition("\n")
    header = bool(sep and len(head)<80 and re.search(r"[·、|]",head))
    text = rest.strip() if header else value.strip()
    cleaned = re.sub(r"^(?:(?:你|您)问的)?这个问题(?:问得很好|很关键|很好|很重要)[，,。！!]\s*", "", text)
    # ASR 题面与模型回显常只差标点。仅去掉完整的同一问，不截断实质回答。
    echo = re.match(r"^([^。？?!！\n]{3,500})[。？?!！]\s*(.+)$", cleaned, re.S)
    if echo and re.sub(r"[\s，,。？?！!]", "", echo[1]) == re.sub(r"[\s，,。？?！!]", "", question):
        cleaned = echo[2].strip()
    if cleaned and cleaned != text:
        return (head+"\n" if header else "")+cleaned
    return value


def ground_result(library, session, i, q, draft):
    """只在候选人已点名毕设或明确选择按简历举例时使用该简历的核读资料。"""
    if not draft or not session.resume or not hasattr(library,"project_card"):
        return draft
    choose = draft.label in ("项目选择待确认 · 开场示例", "待选择具体经历 · 讲述思路")
    result = re.search("成果|交付|产出",q) and re.search("毕业设计|毕业论文|毕设",draft.source)
    if not (choose or result):
        return draft
    note = library.project_card(session.resume, "项目介绍",session.job)
    if not note or not isinstance(note,tuple):
        return draft
    evidence, source = note
    if not all(s in evidence for s in ("参考结果","逐行比对")):
        return draft
    components = evidence.strip("。").split("。")
    metric = next((c for c in components if re.search(r"比对了.{0,16}行",c)),"")
    method = next((c for c in components if "逐行比对" in c),"")
    if choose and draft.label.startswith("项目选择"):
        text = "我想用毕业设计举个例子。"+components[0]+"。关键是输出能不能和参考结果对得上。"
    elif choose:
        text = method+"。"+(metric+"。" if metric else "")
    elif re.search("这个吗|怎么|怎样|是不是",q) or not metric:
        text = draft.text
    elif any(metric in t.get("short","") for t in session.turns[max(0,i-6):i]):
        text = draft.text+"这批样本只说明已测路径的情况。"
    else:
        text = draft.text.split("。")[0]+"。"+method+"。"+metric+"。"
    return Draft("工程核读 · 交付与验证",text, draft.source+"\n"+source,material=evidence)
