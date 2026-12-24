"""按当前简历的具体工程检索问答。主题词、问题和追问来自已确认的非个人技术笔记。"""
from dataclasses import dataclass
import re

from .library import PROJECT_NUMBER, _key
from .voice_draft import Draft

_STOP = re.compile(r"竞赛|比赛|实习|薪资|家人|加班|职业规划|爱好|考试|学校|考研|课程归属|课设是|是谁|导师|确认一下学校")
_RESET = re.compile(r"新问题|下一个问题|切换(?:到|话题|项目)|换个话题|换个项目|抛开|不谈|换到.{0,6}(?:项目|经历|岗位|实习|竞赛|话题)|另一个项目|无关|不结合")
_CUE = re.compile(r"你|您|项目|终端|板子|开发板|题目|这个|那个|这里|简历|当时|用的|用到了|做的")
_OVERVIEW = re.compile(r"介绍|概述|概括|总体|架构|整体|主[要体]|哪些功能|干什么|做什么|做了什么|讲讲|讲一下|说说|什么样的.{0,5}项目|是什么项目")
_GENERIC = re.compile(r"为什么|是不是|会不会|可不可以|能否|能不能|可以|怎么|哪个|如果|那么|怎样|时候|具体|这个|什么|这个项目|一下|用了|你们|如何|有没有|介绍|有哪些|哪里|是否|能不能|项目")
_CONT = re.compile(r"^(?:那|然后|所以|再|具体|这个|这时|这样|刚才|这里|换成|它|还有|如果|为什么|如何|怎么|假如|会不会|有没|要是|能不能)")
_WORD = re.compile(r"[a-z][a-z0-9_+-]{2,}|毕业设计|毕业论文|课程设计|实习|比赛|图像处理|温湿度|数据采集|采集终端|单片机|环境监测|嵌入式")
_SWITCH = re.compile(r"(?:换到|切换到|回到|回过头说|换个项目|换一个项目|另一个项目)")
_BOUNDARY = re.compile(r"抛开|不谈|不结合|无关|不考虑项目|不说项目|一般来说|通用问题|脱离项目")
_PERSONAL = re.compile(r"实习|家庭|求职|简历|公司|职业|待遇|薪水|岗位|课程设计|课设|优缺点|弱点|缺点|失败经历")
_LEAD = re.compile(r"假设|假如|现在|给你|给您|一[个块台套份]|说说|说一下|请你|问一下|具体|这个问题")
_FAULT = re.compile(r"复位|重启|卡死|溢出|掉电|白屏|黑屏|丢帧|丢包|超时|错位|冲突|失效|不通|错误|无响应|连不上|不工作")
_DIAGNOSE = re.compile(r"排查|调查|定位|没反应|怎么查|不通|无响应|连不上|没响应|没有响应|排除|不工作")
_VERIFY = re.compile(r"验证|复现|证明|压测|测试|(?:怎么|如何|怎样)测")
_PARTICLE = re.compile(r"(?<=[\u4e00-\u9fff])的(?=[\u4e00-\u9fff])")


def _norm(text):
    compact = re.sub(r"[，。,.?!？、！：:”“‘’\s-]", "", _key(text)).replace("毕设", "毕业设计")
    return _PARTICLE.sub("", compact)


def _grams(text):
    text = _GENERIC.sub(" ", _LEAD.sub(" ", text))
    return {s[i:i+2] for s in re.findall(r"[\u4e00-\u9fff]+", text)
            for i in range(len(s)-1)}


def _terms(entry):
    head = entry.splitlines()[0].casefold().replace("毕设","毕业设计")
    features = {_norm(x) for x in _WORD.findall(head)}
    if "毕业设计" in features or "毕业论文" in features:
        features.update(("毕业设计", "毕业论文"))
    for word in list(features):
        match = re.match(r"[a-z]{2,}\d{2,}", word)
        if match:
            features.add(match[0])
    return {x for x in features if x not in ("项目", "设计", "系统")}


def _aliases(entry, rows):
    terms = _terms(entry)
    for _,body in rows:
        for aliases in re.findall(r"(?m)^关联对象：(.+)$",body):
            terms.update(t for t in _tokens(aliases) if len(t)>=3 or (len(t)==2 and re.fullmatch(r'[一-龥]{2}',t)))
    return terms


def _chosen(entries, q):
    # An explicit destination can follow a reference to the project being left.
    q = _SWITCH.split(q)[-1]
    ordinal = PROJECT_NUMBER.search(q)
    number = 0
    if ordinal:
        token = ordinal[1].replace("两","二")
        number = int(token) if token.isascii() else "一二三四五六七八九十".index(token)+1
    query = _norm(q)
    matches = []
    for n,e,rows in entries:
        terms = _aliases(e,rows)
        matches.append(({t for t in terms if t in query and (
            len(t)>2 or re.search(r"板|模块|固件|硬件|套件|终端|芯片|设备|项目",q))},n))
    # A shared platform name alone never resolves two resume entries.
    winners = [n for hits,n in matches if hits and not any(hits < other for other,_ in matches)]
    if number:
        return number if not winners or number in winners else -1
    if len(winners)>1:
        return -1
    return winners[0] if winners else 0


def _tokens(text):
    return tuple(t for s in text.split("|") if (t := _norm(s)))


def _scope(entries, session, i):
    # Only questions and retrieval provenance are eligible. Generated answers
    # and later turns cannot create an anchor or supply personal evidence.
    for t in reversed(session.turns[max(0,i-6):i]):
        q = t["q"]
        if _STOP.search(q) or _BOUNDARY.search(q):
            break
        source = t.get("source","")
        n = _chosen(entries, q)
        if source.startswith("【工程练习｜"):
            matched = next((num for num,_,rows in entries
                            if any(source.startswith("【"+name+"】") for name,_ in rows)),0)
            if not matched or (n and n != matched):
                break
            return matched
        if n:
            return max(0, n)
        if _RESET.search(q) or _SWITCH.search(q) or _PERSONAL.search(q):
            break
        for number,_,rows in entries:
            if any("【"+name+"】" in source for name,_ in rows):
                return number
        if source and "工程核读" not in source and not _CONT.search(q):
            break
    return 0


def _card(library, session, text, subject):
    """Use only title-bound engineering evidence, even when no Q/A bank exists."""
    if "毕业设计" not in _terms(text) or not hasattr(library, "project_card"):
        return None
    if re.search(r"仪器|示波器|探头|网络|一般来说|举个例子|什么是|其他项目", subject):
        return None
    for topic, pattern in (
        ("模块分工", r"现成|第三方|厂商核|自研|模块分工|手写|复用.{0,5}ip"),
        ("硬件工作", r"负责|亲自|本人|动手|硬件工作"),
        ("资源余量", r"资源.{0,8}(?:占|余|够|紧|剩|扩|算)|(?:lut|dsp|bram).{0,8}(?:多少|比例|资源)"),
        ("器件资源", r"器件选型|资源种类|哪些资源"),
        ("时钟来源", r"时钟.{0,6}(?:谁|来自|哪|频率|源)|用户时钟|逻辑时钟"),
        ("开发工具", r"开发环境|开发工具|工具链"),
        ("项目介绍", r"数据流|数据通路|数据链路|结果.{0,10}(?:主机|电脑|导出)|介绍|概述|概括|主要内容|总体架构|整体流程"),
    ):
        if re.search(pattern, subject):
            result = library.project_card(session.resume, topic, session.job)
            if isinstance(result, tuple) and len(result)==2 and all(result):
                answer, ref = result
                return Draft("本机工程核读 · "+topic, answer, ref, material=answer)
            break
    return None


@dataclass
class Note:
    name: str
    tags: list
    question: str
    answer: str
    deep: str
    reply: str
    basis: str
    groups: tuple = ()
    depth_tags: tuple = ()
    ellipsis: tuple = ()
    clarification: str = ""

    @staticmethod
    def parse(name, body):
        fields = dict(line.split("：",1) for line in body.splitlines() if "：" in line)
        try:
            return Note(name, [_norm(tag) for tag in fields["主题词"].split("|") if len(tag.strip())>=2],
                        fields["主问"], fields["口述"], fields["追问"], fields["深入"], fields["依据"],
                        tuple(_tokens(g) for g in fields.get("组合词","").split("+") if g),
                        _tokens(fields.get("追问词","")),
                        _tokens(fields.get("承接词","")), fields.get("澄清",""))
        except KeyError:
            return None

    def rank(self, query, grams, previous):
        tags = {tag for tag in self.tags if tag in query}
        # 同一个词的长短形式不能重复加分。
        hits = [min(6, len(tag))+int(bool(re.fullmatch(r"[a-z][0-9]",tag))) for tag in tags
                if not any(tag != other and tag in other for other in tags)]
        tag_score = max(hits, default=0) * 2 + max(0,len(hits)-1)*3
        # 问故障时先选匹配现象的资料，避免长型号词压过实际故障。
        if any(_FAULT.search(tag) for tag in tags):
            tag_score += 5
        def similarity(text):
            text = _norm(text)
            exact = 100 if text == query else 0
            return exact + 3*len(_grams(text) & grams)
        main = similarity(self.question)
        depth = similarity(self.deep)
        # 区分介绍、故障定位和验证。仅在已匹配主题时比较意图，避免任意借用其他设备的排障步骤。
        intent = _DIAGNOSE if _DIAGNOSE.search(query) else _VERIFY if _VERIFY.search(query) else None
        matched_depth = False
        if tags and intent:
            main += 6 * bool(intent.search(self.question))
            matched_depth = bool(intent.search(self.deep))
            depth += 6 * matched_depth
        related = "【"+self.name+"】" in previous
        # Independent symptom and object cues supplied by this project.
        # Requiring each group avoids a hit from a generic verb on its own.
        if len(self.groups)>=2 and all(any(t in query for t in group) for group in self.groups):
            # 多条笔记都满足组合条件时，优先更具体的对象和动作。
            main += 18 + min(10, sum(max(len(t) for t in group if t in query) for group in self.groups))
        if related and any(tag in query for tag in self.depth_tags):
            depth += 29
        if related and main<9 and depth<9:
            depth += min(6, 2*len(grams & _grams(_norm(self.reply))))
        score = tag_score + max(main, depth) + int(related and depth>0)*3
        if matched_depth and not intent.search(self.question) and tag_score >= 6 and main < 100:
            return score, True
        return score, (depth > main and (related or depth>=9 or matched_depth)) or (related and main==depth and main>0)


def _checks(rows, name, depth):
    """仅取命中条目的本问或追问字段。组间都要命中，组内同义词任选。"""
    body = next((body for key,body in rows if key == name), "")
    fields = dict(line.split("：",1) for line in body.splitlines() if "：" in line)
    prefix = "深入" if depth else "口述"
    groups = tuple(tokens for group in fields.get(prefix+"核对","").split("+")
                   if (tokens := _tokens(group)))
    conflicts = _tokens(fields.get(prefix+"存疑",""))
    if not (groups or conflicts):
        return ()
    return groups, conflicts, fields.get(prefix+"举例","")


def check_project_output(draft, value, detail):
    """保留通过核对的自由表达。落空时退至本问的核读内容，避免发出反向结论。"""
    if not draft or value == draft.text or not draft.focus:
        return value
    # 非个人工程笔记能说明代码和验证范围，不能推出谁做过哪些事。
    if re.search(r"(?:本人|我们|我)(?:曾经|曾|当时|在项目中|主要|具体|实际|独立|亲自|全程|已经|自己|是|来|也)*"
                 r"(?:负责|参与了|完成了|独立完成|亲自|带领|主导|做过|实现了|实测|上板验证了)",value):
        return draft.text
    if not draft.review:
        return value
    required, conflicts, example = draft.review
    text = _norm(value)
    if (any(term in text for term in conflicts)
            or any(not any(term in text for term in group) for group in required)):
        return draft.text + (example if detail else "")
    return value


def project_draft(library, session, i, q):
    if not session.resume or not hasattr(library,"project_materials") or _STOP.search(q) or _BOUNDARY.search(q):
        return None
    entries = library.project_materials(session.resume, session.job)
    if not isinstance(entries, list) or not entries:
        return None
    current = _chosen(entries, q)
    if current == -1 or (not current and (_RESET.search(q) or _SWITCH.search(q))):
        return None
    if (current and not re.search(r"项目|终端|简历|霸道|野火",q) and re.search(r"也|型号|厂商|系列",q)
            and any(re.search(r"竞赛|比赛|实习",t["q"]) for t in session.turns[max(0,i-3):i])):
        return None
    previous = session.turns[i-1].get("source","") if i else ""
    prior = 0 if current else _scope(entries, session, i)
    query = _norm(q)
    if not (current or prior):
        return None
    entry = next((item for item in entries if item[0]==(current or prior)), None)
    if not entry:
        return None
    _, text, rows = entry
    if not current and (_PERSONAL.search(q) or re.search(r"毕设|毕业设计|另外|竞赛",q)):
        return None
    # 去除只用于定位工程的词，否则每道题都会召回项目介绍。
    subject = query
    terms = _aliases(text,rows)
    for t in sorted(terms, key=len, reverse=True):
        if len(t) >= 4:
            subject = subject.replace(t, " ")
    grams = _grams(subject)
    notes = [n for name,body in rows if (n:=Note.parse(name,body))]
    if not notes:
        return _card(library, session, text, subject)
    preceding = next((n for n in notes if "【"+n.name+"】" in previous),None)
    if preceding and not current and re.fullmatch(
            r"(?:那|你|您|再|具体|准备|打算|这个|该|会|能)*(?:怎么|如何|怎样)(?:验证|测试|测|证明|复现|验收)(?:它|一下|呢|的|这个|效果|结果|是否有效)*", query):
        # 同一工程的验证方法需匹配刚问过的对象，不能把“如何验证”当成任意的追问。
        main = _grams(_norm(preceding.question + preceding.answer + preceding.reply))
        validation = [n for n in notes if n != preceding and re.search(
            r"怎么验证|怎么测|怎样验证|如何验证|怎么证明|如何证明|怎样证明|怎么复现|怎么验收", n.question)]
        related = [(len(_grams(_norm(n.question+n.answer)) & main), n) for n in validation]
        if any(tag in subject for tag in preceding.depth_tags):
            subject = _norm(preceding.deep)
            grams = _grams(subject)
        elif related and max(score for score,_ in related) >= 3:
            subject = _norm(max(related,key=lambda item:item[0])[1].question)
            grams = _grams(subject)
        elif re.search("测|验证|观察|试验|复现|证明|验收", preceding.deep):
            subject = _norm(preceding.deep)
            grams = _grams(subject)
        else:
            return None
    ranked = [(n.rank(subject, grams, previous),n) for n in notes]
    # 省略对象的短追问只能从紧邻的同项目原题借用对象，不从建议答案借用。
    # 笔记需显式允许这种问法，且满足剩下所有组合条件。并列候选不猜。
    omitted = None
    if (preceding and prior and len(query)<=18 and _CONT.search(q)
            and not re.search(r"另外|换个|其他|别的|再问|转到",q)
            and max(rank[0] for rank,_ in ranked)<9):
        last_q = _norm(session.turns[i-1]["q"])
        matches = [n for n in notes if n.ellipsis and len(n.groups)>=2
                   and any(t in query for t in n.ellipsis)
                   and any(t in last_q for t in n.groups[0])
                   and all(any(t in query for t in group) for group in n.groups[1:])]
        if len(matches)==1:
            omitted = matches[0]
            ranked.append(((9,False),omitted))
    (score, depth), best = max(ranked, key=lambda p:p[0][0])
    specific = any(t in query and re.search(r"[a-z]",t) and re.search(r"\d",t) for t in best.tags)
    has_tag = any(t in subject for t in best.tags)
    if score < 5 and not specific or (score<9 and not has_tag and not (preceding and best==preceding)):
        if not current and re.fullmatch(
                r"(?:那|然后|所以|再|这|个|还|可以|你|能|具体|详细)*(?:为什么|还有|然后|怎么办|怎么做|展开|举例|怎么处理|比如|讲讲|说说|再讲)(?:这样|呢|吗|一下|一点)*",query):
            last = preceding
            if not last or last.reply in session.turns[i-1].get("short",""):
                return None
            best, depth = last, True
        elif current and _OVERVIEW.search(q) and not re.search(r"谁|分工|负责|归属|独立|自己|练习|实习",q):
            best = next((n for n in notes if "项目介绍" in n.tags),None)
            if not best:
                return _card(library, session, text, subject)
            depth = False
        else:
            return _card(library, session, text, subject)
    if not current and not (specific or _CONT.search(q) or _CUE.search(q) or score>=6):
        return None
    if not current and not has_tag and score<6 and not depth:
        return None
    answer = best.reply if depth else best.answer
    if omitted is best and best.clarification:
        answer = best.clarification
    if best == preceding and answer in session.turns[i-1].get("short",""):
        if not depth and re.search(r"为什么|为何|原因", q):
            # 同一条目重复追问原因时保留原因，不用另一道题的参数来替换。
            answer = best.answer.split("。")[0]+"。"+best.reply
        elif not depth and _CONT.search(q):
            answer = best.reply
            depth = True
        elif not current:
            return None
    ref = (f"【{best.name}】\n项目　{text.splitlines()[0]}\n{best.question}\n{best.answer}\n"
           f"追问　{best.deep}\n{best.reply}\n依据　{best.basis}\n这是工程练习，不能据此推断个人分工或上板实测。")
    if omitted is best and best.clarification:
        ref += "\n需澄清对象　" + best.clarification
    review = _checks(rows, best.name, depth)
    if review and review[2]:
        ref += "\n工程举例　"+review[2]
    return Draft("工程练习 · " + best.name.split("｜")[-1], answer, ref, review=review,
                 focus=best.deep if depth else best.question,
                 material=best.answer + "\n相关追问　"+best.deep+"\n"+best.reply)
