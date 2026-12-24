"""从本轮之前的对话恢复指代。生成的回答不进入候选人的事实来源。"""
import re

from .voice_draft import Draft


_CHANGE = re.compile(r"换个话题|换个问题|换一个项目|下一个问题|不谈这个|另一个项目|另外一个项目|换个项目|换个方向|下一题")
_PRIVATE = re.compile(r"[\w.+-]+@[\w.-]+|(?<!\d)1\d{10}(?!\d)|https?://\S+|(?:电话|手机号码|邮箱地址|微信号|住址|联系地址)[^\n。]*")
_FILL = re.compile(r"[\W嗯哦诶啊呃哎]")
_ACTION = re.compile(r"思路|怎么|如何|怎样|想法|为什么|接下来|改进|打算|假[设如]|如果|计划|技术手段|考虑|提升|提高|哪一步")
_HIRING = re.compile(r"投递|网申|求职|简历|招聘信息|岗位信息|招[聘工]网站|投邮箱|职位信息|应聘")
_TECH_CHANGE = re.compile(r"新项目|毕业设计|毕设|实习|在学校|电路|电压|芯片|FPGA|STM32|协议|算法原理|寄存器|编程语言|内存", re.I)
_BEHAVIOUR = re.compile(r"优缺点|优点|缺点|短板|挫折|失败|经历.{0,6}困难|冲突|最难忘|最遗憾|没达到|印象最深|压力|不足之处")
_RELEASE = re.compile(r"成果|产出|交付|做成了什么|最终.{0,5}结果|落地.{0,4}效果")
_NEXT = re.compile(r"那|然后|这|刚才|具体|当时|你|您|还|为什么|能|原因|再|如果|假如|后来|如何|怎样|怎么|有|最大的|改成|换成")
_EXAM = re.compile(r"考研|读研|升学|研究生|备考|再考|考试.{0,4}工作|考完|考得|考的不好")
_EMPLOY = re.compile(r"就业|工作|求职|入职|投递|投简历|应聘")
_AREA = re.compile(r"城市|地区|地点|哪里|哪边|哪儿|哪些地方|留在")
_FIELD = re.compile(r"FPGA|PCB|DSP|嵌入式(?:软件|硬件)?|电路设计|软件开发|硬件开发|图像处理|产品算法|数据分析|测试开发|机械设计|产品设计|计算机视觉|自动化",re.I)
_NEGATED = re.compile(r"没(?:有)?|不(?:是|想|打算|准备|会|确定|愿意|考虑|太|再)|还没|并非|放弃|想错|记错|改口|说错|纠正|待定|犹豫")
_REST = re.compile(r"单双休|单休|双休|周末|调休|休息日")
_TIME = re.compile(r"时钟|频率|主频|分频|PLL|FCLK|CLK",re.I)
_FREQUENCY = re.compile(r"(?:\d+(?:\.\d+)?|[一二两三四五六七八九十百点]+)(?:兆(?:赫兹)?|[GMK]?Hz)",re.I)


def _cutoff(rows, turn, i):
    """没有明确起点时不把追加到旧题下的转写当作已知证据。"""
    ids = [n for n in turn.get("transcript_rows") or [] if isinstance(n,int) and 0 <= n < len(rows)]
    if ids:
        return min(ids)
    return next((j for j,row in enumerate(rows) if row.get("who")=="system" and row.get("turn")==i),0)


def _history(session, i):
    """按转写归属和提问起点截断，避免队列延迟或重生成使用后面的自述。"""
    turns = session.turns
    rows = getattr(session, "transcript", [])
    end = _cutoff(rows, turns[i], i)
    by_turn = {}
    for row in rows[:end]:
        if row.get("who") == "mic":
            by_turn.setdefault(row.get("turn"), []).append(row["text"])
    history = []
    for j in range(i-1, max(-1, i-13), -1):
        t = turns[j]
        a = "\n".join(by_turn.get(j, [])) if rows else t.get("answer", "")
        a = re.sub(r"\s+", "", _PRIVATE.sub("", a))
        history.append((j, t["q"], a[:500] + "…" + a[-480:] if len(a)>1000 else a))
        if _CHANGE.search(t["q"]):
            break
    if not i and end:
        opening = "".join(r["text"] for r in rows[max(0,end-12):end] if r.get("who")=="mic")
        if opening:
            history.append((-1,"",re.sub(r"\s+","",_PRIVATE.sub("",opening))[-400:]))
    before = " ".join(r["text"] for r in rows[max(0,end-24):end] if r.get("who") == "system")
    return history, _PRIVATE.sub("", before)[-420:]


def _last_spoken(history):
    """隔着一次未获实质回应的复述，仍可查到上句。跨新题时停止。"""
    for record in history[:2]:
        _,prompt,spoken = record
        if _FILL.sub("",spoken):
            return record
        if _CHANGE.search(prompt) or _TECH_CHANGE.search(prompt) or re.search("家庭|薪资|待遇|加班",prompt):
            break
    return None


def _carry(q, history, before, suggest):
    """先找本人在当前话题下提供的前提，再决定能否回答新属性。"""
    prev, spoken = history[0][1:] if history else ("","")
    q = re.sub(r"\s+", "", q)
    if re.search(r"到岗|入职时间|多久入职|待遇|薪资|父母|亲戚|住址|身份证",q):
        return None
    # 对方在确认候选人刚才的反问，不能把对方介绍的制度说成本人承诺。
    if _REST.search(q) and re.search("你.{0,4}(?:问|指|说|意思)|你的意思",q) and re.search(
            "加班|调休|放假|休息|周末|单休|双休",spoken):
        return suggest("我想确认一下周末的实际安排。正常一周能休几天？如果交付前周末需要到岗，之后一般怎么调休？",
                       history[:1],label="本场反问 · 休息安排")

    if re.search(r"为什么|为何|原因|怎么考虑|怎么想",q) and not re.search("公司|行业|实习|项目|学校|团队",q):
        if re.search(r"留在|去.{1,8}(?:工作|发展)|选.{0,5}城市|地点",q) and re.search(
                "想找|想去|考虑去|准备去|打算去|愿意去|想留",spoken) and not _NEGATED.search(spoken):
            field = _FIELD.search(spoken)
            if field and not re.search(r"研发中[心新]|研发团队|总部|分部",before):
                return suggest(f"我会先看当地有没有机会做{field[0]}相关的工作。对我来说，能不能参与一次从需求到验证的完整过程，比单看城市名气更重要。",
                               history[:1],label="城市选择 · 可选理由")
        prior = _last_spoken(history)
        evidence = prior[2] if prior else ""
        if _EMPLOY.search(q+prev+evidence) and _EXAM.search(q+evidence) and not re.search(
                "怎么样|考得|考的|时间|多久|几月|多少|哪年|哪次|报考|学校|是不是|吗|对吗",q):
            choice = re.search(r"(?:决定|确定|先|打算|准备|选择|优先|想)(?:好|先|要|现在|直接|优先|去|参加){0,4}(?:就业|找工作|工作)",evidence)
            if choice and not _NEGATED.search(evidence[choice.end():]) and not re.search(
                    r"不|没|未|假如|如果|可能|是否|还在考虑|建议|希望|问我|让我|家人|老师|同学|朋友|打比方",
                    re.split(r"[，。！？,]",evidence[:choice.start()])[-1]):
                return suggest("我刚才提到现在优先工作。我希望把在学校做过的练习放到实际需求里，经历一次从实现、测试到交付的过程，再根据碰到的具体问题决定下一步学什么。",
                               [prior],label="求职选择 · 可选理由")

    if not history or not spoken:
        return None
    # 当题面缺了关键名词，优先澄清所指对象。不能把频率直接当成特定端口。
    if (_TIME.search(prev+before[-90:]) and _FREQUENCY.search(spoken)
            and re.search(r"什么|哪一?[条路个]|哪里|哪边|怎么来的|指的|输入还是输出",q)
            and not re.search("型号|厂商|项目|公司|成绩|学校|天线|带宽|功耗|电压|接口|数据率",q)
            and (_TIME.search(q) or len(q)<=9)):
        return suggest("您问的是时钟源、分频后的输出，还是逻辑实际使用的时钟？只凭一个频率不能确定端口。我会沿时钟连接核对输入、倍分频参数和最终输出，再看时钟报告。",
                       history[:1],label="时钟指代 · 先澄清")
    if re.search("型号|哪款|哪一款|哪颗",q) and not re.search("忘了|记不清|记不住|不确定",spoken):
        boards=re.findall(r"单片机|开发板|嵌入式|芯片|板卡|FPGA|微控制器",spoken,re.I)
        if boards and re.search("比赛|竞赛|参赛|赛题|[杯组]|项目",prev+spoken) and re.search(
                "另一个|另外|还有一个|第二[项个次]|分别|另一[个项场]|两[项个次场]",spoken) and not re.search(
                "第[一二三四五六七八九十0-9]|具体型号|厂商|哪家公司|传感器|电机|屏幕",q):
            return suggest("您指的是刚才哪一项用的器件？我想把几套硬件分开说，具体型号要看对应工程选的目标器件和实物丝印，不能拿另一块板子的型号代替。",
                           history[:1],label="器件指代 · 先澄清")
    if re.search(r"专业课|专业方向",before[-80:]+prev) and re.search("课|修|学过|技术|设计",spoken) and re.fullmatch(
            r".{1,4}课[呢吗啊呀？?。]*",q) and not re.search("基础|公共|专业|课程|几门|哪门|最|必修|选修|实验",q):
        return suggest("您是想了解专业课之外的基础课，还是希望我从刚才提到的课程里挑一门展开？",
                       history[:1],label="课程类别 · 先澄清")
    return None


def followup_draft(session, i):
    q = session.turns[i]["q"]
    if _CHANGE.search(q) or re.search(r"电话|微信号|住址|银行卡|薪资范围|期望薪|能否入职", q):
        return None
    history, before = _history(session, i)
    prev = history[0][1] if history else ""
    last = history[0][2] if history else ""

    def matches(pattern, n=3, limit=2):
        found = []
        for j, anchor, a in history[:n]:
            hit = re.search(pattern, a)
            if hit:
                found.append((j, anchor, a[max(hit.start()-45,0):hit.end()+85]))
            if len(found) == limit:
                break
        return found

    def suggest(answer, rows=(), *, goal="", label="练习示例"):
        lines = [(f"第{pos+1}题本人转写　" if pos>=0 else "开场本人转写　")+a for pos, _, a in reversed(rows)]
        if goal:
            lines.append("本轮目标　" + goal)
        source = "\n".join([f"【{label}】", "转写可能有误。建议说法不代表本人承诺或已完成的工作。", *lines])
        return Draft(label, answer, source)

    carry = _carry(q,history,before,suggest)
    if carry:
        return carry

    if re.search(r"(?:大概|简单|稍微|先).{0,5}介绍.{0,6}(?:个人|自己|情况)", q) and i<3 and not re.search(r"公司|项目|实习|学校",q):
        job = re.sub(r"[^\w+/-]","",getattr(session,"job",""))[:26]
        if job and re.search("毕业|求职|工作|面试",before+prev):
            return suggest(f"您好，我这次应聘的是{job}。我想用一个具体例子介绍自己，先讲遇到的需求，再说我怎么把需求拆成可以验证的任务，最后说明怎么判断结果达标。",label="岗位开场示例 · 经历待补")
    if "非阻塞" in q and re.search(
            r"FPGA|RTL|Verilog|硬件描述|HDL|赋值", q+prev+getattr(session,"job",""), re.I) and not re.search(
            "IO|I/O|线程|网络|进程|队列|套接字|系统调用",q,re.I):
        return Draft("本机技术参考", "在 Verilog 过程块中，阻塞赋值用 =，下一条语句能读到刚更新的值。"
                     "非阻塞赋值用 <=，执行时先计算右边，在 NBA 区更新左边。比如同一时钟沿写 a <= b 和 c <= a，"
                     "c 取到的是原来的 a。组合逻辑通常用阻塞赋值，寄存器更新用非阻塞赋值。",
                     "Verilog 过程赋值 · AMD UG901，SystemVerilog 事件调度。与连续赋值 assign 区分。")
    if re.search(r"还有.{0,8}问题.*(?:我们|了解)", q) and not re.search("技术问题|算法|代码",q):
        return suggest("我想了解一下，新人入职后通常会先接手哪一块工作？做到什么程度，团队会认为这项任务可以独立交付了？",label="反问示例")
    if re.search("本地部署过.{0,12}模型|模型.{0,12}本地部署过",q) and re.search(r"AI|模型|助手|agent",prev+before,re.I):
        return suggest("使用模型和自己搭推理环境是两件事。如果要本地部署，我会先看显存和上下文长度，选合适的量化版本，再拿同一批实际问题对比响应时间、内存和答题质量。", label="个人部署经历待确认 · 方案示例")
    if re.search(r"一页|一张纸|汇报",q) and re.search(r"资料|调研|规则|政策",q) and re.search("真伪|来源|核对|查证|有效",q):
        period = re.search(r"[一二两三四五六七八九十\d]+(?:个)?(?:周|天|星期)",q)
        return suggest(("如果有"+period[0]+"，" if period else "")+"我会用前半段确定读者要做的决定，再从主管部门和交易机构的原文整理规则，核对生效时间、适用范围和修订版本。后半段挑一个实际情形复算，请同事找反例。最后一页只保留结论、影响、一个算例和原文出处。")
    if re.search("模型|AI",q,re.I) and re.search("真实性|有效性|查证|核验|核实|靠不靠谱",q):
        return suggest("我先把回答拆成能逐条查证的结论。比如模型解释一份规则，我会回到发布方原文，核对版本、生效日和适用对象。涉及计算就自己选一个边界样例复算，另一台模型只用来找疑点，不能代替证据。")
    if re.search("怎么考虑|为什么|什么原因",q) and re.search("预测|负荷|用电",last) and "本地模型" in last:
        return suggest("我刚才提本地模型，主要是考虑原始数据的使用范围和复现。预测效果要按时间留出后面的数据做测试，先跟上周同一时段的结果比，再看高峰时段误差有没有下降。",history[:1])
    # 先解决新增的属性，避免把“何时完成”“有没有成品”误路由到技术简历。
    if re.search(r"你.{0,10}(?:优点|长处|个人优势)",q) and not re.search(r"电路|方案|项目|设计|语言|框架|芯片|协议|技术",q):
        if re.search(r"缺点|短处|不足", q):
            if re.search("优点|长处",prev) and not re.search("缺点|短处",prev) and not last:
                return suggest("再补一个短板。有时我会先讲很多过程，把最重要的结论留到最后。现在我会先说目标和结果，再挑一个最能说明问题的例子展开。",label="性格待确认 · 补充示例")
            return suggest("我会从学习、拆问题和复盘三个角度讲。接到新任务先跑通小例子，遇到故障一次只改一个条件，解决后把复现步骤留给下一次。短板是有时先讲了太多过程，反而把结论放在最后。以后我会先说目标和结果，再补证据。", label="性格待确认 · 可选说法")
        if re.search(r"三[个项点]|3[个项点]", q):
            return suggest("我会把三个优点落在具体做法上。学新东西先找个小例子试，定位问题先缩小范围，和别人沟通时把复现条件和结果写清楚。", label="性格待确认 · 可选说法")
    if re.search(r"用.{0,6}AI|AI.{0,6}(?:工具|东西|编程|开发)|使用.{0,3}AI", q, re.I) and not re.search(r"什么AI|哪[种个款]", q, re.I):
        if re.search(r"效果|环节|场景|哪一", q):
            return suggest("我会优先把输入输出明确的工作交给 AI，比如根据寄存器表生成正常帧和越界帧。预期响应要自己按协议核对，再用独立用例测，避免代码和测试沿用同一个错误。")
    if re.search(r"有什么项目|举个例子|做些什么|什么场景", q) and re.search("AI", prev, re.I) and re.search(r"有用|在用|用过", last):
        return suggest("我会拿一个小功能说明分工。先把输入、输出和异常情况写清楚，让 AI 搭初稿，再单独设计一条会失败的用例，检查改动后有没有影响原来的功能。", history[:1])

    # 业务场景按本人讲过的对象与最近的问题共同识别。目标、量化、取数、转化分别作答。
    work = []
    for record in history:
        if _TECH_CHANGE.search(record[1]) or _BEHAVIOUR.search(record[1]) or re.search(
                "自我介绍|毕业时间|公司地点|留在|能接受|在哪里|哪个城市|考研", record[1]):
            break
        work.append(record)
    context = " ".join(a for _, _, a in work)
    task = " ".join(t for _, t, _ in work[:3]) + before
    if (_HIRING.search(context) and re.search(r"程序|软件|工具|自动|网站|客户端|网页|爬|发邮件|投邮箱|命中率|网站|汇总|JD", context, re.I)
            and not _TECH_CHANGE.search(q) and not re.search(r"期望薪|目前在哪|入职|到岗|你愿意|能接受|亲戚|你家|父母|城市|考研", q)):
        scope = matches(_HIRING, len(work))
        metric = re.search(r"命中率|转化率|转换率|成功率|面试率", context + task)
        channel = re.search(r"邮件|邮箱", context + task)
        if re.search(r"做不下去|还能.{0,4}(?:做|继续)|要不要放弃|继续做|是不是做不了|还有办法",q):
            progress = matches(r"(?:取|拿|做|抓|爬|跑通|完成|实现).{0,5}(?:部分|一些|一批)|(?:部分|有些).{0,5}(?:跑通|成功|拿到)",len(work))
            if progress and not _NEGATED.search(progress[0][2].split("。")[0]):
                return suggest("我会先保留已经跑通的部分，把信息整理和实际申请拆开。先检查岗位、截止日期和原始入口能否逐条核对，再挑一种渠道走完整个流程，其他渠道先保留人工处理。",
                               progress,label="本场进展 · 可行性推演")
        if re.search(r"做了多久|用了多长时间|花了多久|多少天|做了多长时间", q):
            if not re.search(r"(?:做了|花了|写了|用了|开发了).{0,5}(?:天|周|月|年|小时|星期)", context):
                return suggest("您是想了解从最初构想到现在的总时间，还是实际写代码和调试花的时间？", scope, label="工期待本人确认")
        if re.search(r"原型|演示|展示", q) and re.search(r"没.{0,4}做完|没.{0,3}完成|还没.{0,3}好", context):
            return suggest("目前还没做完。我可以先用一条招聘信息说明原型，页面先显示岗位、截止时间和原文链接，点进去再看要求和投递方式。", matches(r"没.{0,4}做完|没.{0,3}完成|还没.{0,3}好"))
        if re.search(r"转[换化]率|命中率.{0,4}叫什么", q) and metric:
            return suggest("这里我会叫投递到面试的转化率。按同一批去重后的有效投递作分母，其中在观察期内收到面试邀请的岗位数作分子。重复邀请只记一次。", scope)
        if re.search(r"从哪里|从哪儿|什么渠道|信息来源|到哪里", q):
            return suggest("如果您问的是信息来源，我会先选企业公开招聘页或学校就业网，保留岗位原文和更新时间，再逐项核对截止日期和申请入口。", scope)
        if re.search(r"技术手段|怎么.{0,6}(?:获取|取数|采集|整理|抓取)", q):
            return suggest("我会先看来源有没有允许使用的导出表或接口，把岗位名、公司、地点、截止日和原文链接整理成统一字段。再按岗位编号去重，抽样回到原网页核对，失效链接单列出来。", scope)
        if re.search(r"假如|假设|如果|给你", q) and (channel or re.search(r"投递|邮件|简历|[份封家]", q)):
            amount = re.search(r"[一二两三四五六七八九十百千万\d]+(?:封|份|条|家|个)", q)
            return suggest("我会先把" + (amount[0] if amount else "这批") + "当成待筛选清单。先核对岗位是否有效、去重，再按岗位要求选简历版本，生成草稿逐一确认。记录每次投递和反馈，失败项单独处理，避免重复发送。", scope)
        if re.search(r"怎么回复|邮件内容|怎么写", q) and channel:
            return suggest("正文先说我申请哪个岗位，再挑岗位最看重的一项要求，用一个项目里的具体做法说明匹配点。末尾标明附件和可沟通的时间，不把整份简历再抄一遍。", scope)
        if re.search(r"简历.{0,5}发|发简历", q) and channel:
            return suggest("邮件标题写岗位和方向，正文只放一条最匹配的项目证据，再说明附件是哪版简历。提交前核对岗位编号、收件人和附件，记录日期方便后续跟进。", scope)
        if metric and re.search(r"提高|提升|增加|改善|优化", q):
            return suggest("我会先按岗位方向分组，找出投得多、收到面试少的那组。再逐条核对硬性要求，把最匹配的项目和验证结果放到简历前面。同类岗位用相同的观察期比较面试邀请比例。", scope)
        if re.search(r"JD|岗位要求|简历.{0,6}优化|针对.{0,6}岗位", last, re.I) and _ACTION.search(q):
            return suggest("我会从岗位要求里挑出最重要的两项，每项对应一段能核对的项目证据。比如岗位看重调试，我就把故障现象、定位步骤和复测方法提前，删掉无关的工具列表。", history[:1])
        if re.search(r"目标|多少.{0,5}邮件|多少.{0,5}简历|达成什么|衡量", q):
            if re.search("达成|做软件|做[个了]程序",q):
                return suggest("我会把第一版的验收条件定成三件事。原网页上的有效岗位能找回来，同一岗位只出现一次，每条都能找到正确的申请入口。可以拿手工整理的一批岗位做对照。",scope)
            if re.search(r"有没有定|定没定", q):
                return suggest("我还得先区分投递量和最终目标。光看发出去多少封容易把重复投递也算进去，我会同时记录有效投递数和后续邀请。",scope,label="目标待本人确认 · 衡量建议")
            if re.search(r"多少|数量", q):
                return suggest("我会先统计符合条件而且仍在招聘的岗位数，再按能逐份核对的时间定投递量。最后用有效回复和面试邀请来判断有没有用。", scope, label="数量待确认 · 目标建议")
            if re.search(r"没定|没有.{0,4}目标", last+q) and re.search("没定|没有.{0,4}目标",context):
                return suggest("刚才我确实没有给出量化目标。我会先选一批符合条件的岗位，记下有效投递数、面试邀请数和耗时，再和手工投递比较。", matches(r"没定|没有.{0,4}目标", len(work)))
            return suggest("这个工具首先要减少重复找岗位的时间。为了看它有没有帮上忙，我会记录每周整理出的有效岗位、每次投递耗时和最后拿到的面试邀请。", scope)
        if re.search(r"怎么个想法|什么思路|思路.{0,8}怎么样|下一步|接下来|怎么推进|怎么继续", q):
            if re.search(r"渠道|方式|验证码|小程序|网申", context):
                if re.search(r"下一步|接下来|继续", q):
                    return suggest("下一步先把一种渠道从头走通。比如只处理邮箱投递，生成带岗位编号的草稿，人工核对后记录状态，再抽样检查有没有漏项或重复。", scope)
                return suggest("我会把岗位汇总和实际投递拆开。不同渠道先用同一张表记录要求和申请入口，能生成草稿的先生成草稿，需要登录或验证的交给本人操作。", scope)
            return suggest("我想先把分散的招聘信息放到同一个列表，按岗位和截止时间筛选，点开能回到原文。再根据投递渠道生成待办，避免重复查找和错过截止时间。", scope)
        if re.search(r"方案.{0,6}(?:在|是).{0,3}[？?]$", q):
            return suggest("您是想问这个方案能不能实现，还是想问做完后用什么结果来验收？", scope, label="问题有歧义 · 先澄清")

    # 反事实和个人选择只给可选表达，绝不从对方的问题反推本人选择。
    if re.search(r"[三五356].{0,5}年.{0,12}(?:规划|目标|打算)|职业规划", q):
        return suggest("我会把前一年的目标定为能独立交付一个模块，包括理解需求、实现和回归测试。再往后争取负责跨模块联调，遇到问题能从现象追到原因，也能把排查方法留给团队。")
    if re.search(r"技术方向|哪个方向|哪一方向", q) and re.search(r"发展|深耕|长期", q) and matches("项目|独立|工作|公司", 2):
        field = re.sub(r"[^\w+/-]", "", getattr(session,"job",""))[:24]
        if field:
            return suggest(f"结合{field}这个岗位，我会从具体模块的开发和联调开始，同时把测试和定位问题的能力练扎实。等到能独立交付，再往系统集成和完整项目负责的方向走。", history[:1])
    if re.search(r"加班|强度", q) and re.search("预期|怎么看|如何看", q):
        return suggest("我想先了解团队平时的节奏和集中交付期有什么区别。比如一周通常有几天需要晚走，联调阶段怎么排班、怎么安排调休？")
    if re.search(r"更愿意|优先选|更倾向|怎么选", q) and re.search("offer|录用|岗位", q, re.I):
        if re.search("主要|更想|倾向|优先", last) and re.search("方向|领域|岗位", prev):
            items = re.findall(r"FPGA|嵌入式|硬件|软件|算法|测试|产品|运营|数据分析", prev, re.I)
            agreed = [x for x in items if x.lower() in q.lower() and re.search(
                r"(?:主要|更想|倾向|优先).{0,6}"+re.escape(x),last,re.I)]
            if len(set(agreed)) == 1 and not re.search(r"不想|不太|不愿|并非|放弃", last):
                return suggest(f"如果两边的团队支持和成长条件差不多，我会优先考虑{agreed[0]}。但我还会问清楚入职后第一个模块做什么、谁来做设计评审，确认能不能把这条技术线做深。", history[:1])
    if re.search(r"家庭|家里|父母|家人", q+last+before[-100:]+"".join(t for _,t,_ in history[:5])):
        if re.search(r"如果|假设|换成|换作|站在", q) and re.search("想知道|想了解|考察|目的|想听", q):
            return suggest("如果我来问，我会想了解两点。第一，家庭环境怎样影响一个人处理分歧和做决定。第二，工作地点和长期发展这类选择，是本人独立考虑的，还是有现实约束需要提前沟通。")
        if re.search(r"交流|沟通|有没有.{0,5}说|聊过", q):
            rows = matches(r"没.{0,8}(?:跟我说|要求|聊过|提过|明确)", 3)
            if rows:
                return suggest("我刚才说的意思是，他们还没有明确跟我提过这方面的要求。平时有没有聊过、有没有要求我按某个方向走，这是两件事。", rows)
        if re.search(r"影响|启发", q) and _LIST_ITEM_END.search(q):
            return suggest("我会从待人接物、遇到困难怎么处理、重要选择怎么做这几个角度来讲。每一点都用一个自己记得清楚的小事说明，再说到它对我现在做事的影响。", label="家庭经历待确认 · 组织思路")
        if re.search(r"留在|老家|安排工", q) and matches(r"没.{0,8}(?:冲突|特殊情况|要求)|靠我自己", 2):
            return suggest("刚才我想表达的是，找工作主要靠自己做决定。工作地点我会结合岗位和生活安排来考虑。", history[:1])
    if re.search(r"(?:想|准备|打算|去|来|留在).{0,7}(?:呢|吗|么|嘛|吧|[？?])|城市|地方|留在", q):
        reasons = matches(r"学到|学习机会|发展机会|研发中心|个人发展|成长空间|学.{0,4}东西", 3)
        if reasons and re.search(r"留在",q):
            return suggest("原来考虑的城市我仍然愿意了解。我主要想比较两个团队分别负责哪些模块、平时怎么联调，有哪些机会能跟着完整做一轮产品。",reasons)
        if reasons and re.search(r"城市|工作地点|首选|地点|哪里", q):
            return suggest("我会先比较具体团队能让我参与哪些工作、有没有人给评审反馈。城市是考虑因素之一，如果两边都有合适岗位，我想先了解各自承担哪个产品和研发环节。", reasons)
        if re.search("为什么|为何", q) and matches(r"(?:想去|改.{0,4}去|想留在|打算去)", 2):
            if re.search("研发中[心新]|研发团队|总部|分部", before):
                return suggest("我刚才改变倾向，主要是听到您介绍了团队分布。我想更靠近做产品研发和联调的同事，碰到问题可以一起看现场、尽快验证。具体也得看这个岗位所在的小组。", matches("想去|想留在|打算去", 2))
    if re.search(r"离家|离.{0,3}家近|回家.{0,5}方便", q):
        return suggest("我会比较从住处到家门口的总时间、换乘次数和往返成本。地图距离近，实际回家未必更方便，这一点我会和岗位机会一起考虑。")
    if re.search(r"赚钱|收入|工资|薪酬|待遇|赚更多", q) and re.search("为什么|为何|相比", q) and matches("学到|个人发展|成长", 2):
        return suggest("我看重学习机会，是因为我希望下一次遇到类似问题时能自己定位、独立交付。收入也重要，待遇能满足生活需要时，我更愿意比较半年后能多承担哪些工作。", matches("学到|个人发展|成长", 2))

    if re.search("型号|系列|厂家|厂商", q) and re.search(r"记不清|不确定|记不住|忘了", last):
        return suggest("具体型号我现在记不准，也不能凭编程方式相似就认定厂商或系列。我会回去看板卡丝印和工程里选的目标器件，再给您准确名称。", history[:1], label="本场自述 · 型号未定")
    if re.search(r"这个问题|怎么回答|想到什么.{0,3}答|回答思路", q) and re.search(r"怎么思考|怎么来思考|怎么回答|想到什么", q):
        rows = matches("交往|学习能力|学习的方法|相处|做决定|沟通", 2)
        if rows and re.search(r"影响|家人|家庭|父母", " ".join(t for _,t,_ in history[:5])):
            if "想到什么" in q:
                return suggest("刚才确实是边回忆边回答，讲了相处方式和学习方法，但还没有把每个例子跟它对我的影响对应起来。",rows)
            return suggest("刚才我是按自己受影响的方面来回忆的，先想到怎么跟人相处，再想到学习方法。重新组织的话，我会每一点先给一个具体例子，再说它怎样影响我现在做事。", rows)

    if re.search(r"学校.{0,6}(?:有什么|有哪些)[？?。]*$",q):
        return suggest("您希望我先讲在校项目、竞赛，还是实习经历？",label="范围待确认")
    if re.search(r"实习.{0,20}项目|项目.{0,20}实习",q) and re.search(r"讲|说说|挑|聊聊",q):
        return suggest("我选一个能把过程和结果讲清楚的项目。先说它要解决什么问题，再说我怎么验证最后交付的东西能用。",label="项目选择待确认 · 开场示例")
    if re.fullmatch(r"(?:整个|讲讲|说说|这个|项目)*(?:过程|经历).{0,7}(?:结果|成果|产出)[？?。]*",q) and re.search("项目|实习",prev):
        return suggest("我会挑一次具体的调试来讲。先说预期和实际结果差在哪里，再讲怎样逐步缩小范围，最后用同一组输入复测，说明修复前后的差别。",label="待选择具体经历 · 讲述思路")
    if _RELEASE.search(q) and not re.search(r"认可|获奖|使用者|销量|机构", q):
        n = next((k for k,(_,t,_) in enumerate(history[:7])
                  if re.search("换个项目|另一个|实习|工作经历|竞赛|比赛|下一个|新问题|换个话题",t)),7)
        rows = matches(r"毕业设计|毕设|毕业论文|验证流程|板级|交付物|样机|开发板", n, 3)
        if rows and re.search(r"毕设|毕业设计|论文|开发板", " ".join(x[2] for x in rows)):
            topics = "".join(a for _,_,a in history[:n])
            if "验证流程" in topics and re.search(r"这个吗|算|就|对不对|是吗", q):
                return suggest("只说提出了流程确实不够。流程是方法，结果要看它能不能把同一组输入下的预期输出和实际输出放在一起，让别人也能检查差异在哪里。", rows)
            if re.search("开发板|硬件|板级", topics):
                if "验证流程" in topics and re.search("怎样|怎么|不对", q):
                    return suggest("我会从可验收的结果倒推。给定输入后，能拿到板端输出，知道它和参考结果哪里一致、哪里有差异。只有流程图，还不能证明最后的实现达到了这个目标。",rows)
                if re.search("毕业论文|论文",topics) and matches("商用|认可|机构",3):
                    return suggest("按毕业设计的目标，我交付的是论文和能检查结果的硬件实现。要说明技术价值，我会展示输入、板端输出和比对记录。至于商业采用或机构认可，需要另外的证据。",rows)
                if re.search(r"最大|关键|核心|最主要", q):
                    return suggest("如果只挑一项，我会讲把模型做到硬件端、让结果可以核对这件事。论文记录了设计思路，验证时还要能拿出同一组输入和对应输出，说明哪些环节已经跑通。", rows)
                return suggest("刚才我讲了很多过程，交付物可以分开看。毕业设计里有模型和硬件实现，验证时我会选一组固定输入，对照参考结果和板端输出，说明哪些步骤跑通、哪些还需要补测。", rows)

    # 允许跨越简短反问，但不得借用上轮模型输出，不能忽略新主题或反向否定。
    if (_ACTION.search(q) or re.search(r"例子|原因|改善|怎么办|具体说|后来呢|结果呢|反思|怎么克服", q)) and not (
            _TECH_CHANGE.search(q) or re.search(r"家庭|父母|专业|城市|学校|考研|薪|钱|加班|公司|技术|岗位|行业|课程|项目", q)):
        for pos, anchor, a in history[:4]:
            clean = _FILL.sub("", a)
            if _BEHAVIOUR.search(anchor) and len(clean) >= 7 and _NEXT.search(q):
                excerpt = a[:230] + ("…" + a[-160:] if len(a)>390 else a[230:])
                return Draft("本场自述 · 追问整理", "", f"【第{pos+1}题本人转写】\n{excerpt}", excerpt, anchor[:150])
            if len(clean)>6 or _TECH_CHANGE.search(anchor) or re.search("薪资|加班|城市|公司|岗位|兴趣|家庭|父母", anchor):
                break
    return None


_LIST_ITEM_END = re.compile(r"[一二两三四五六七八九十\d]+个?(?:点|方面|因素|影响)[？?。]*$")


def pending_detail(session, i, default):
    """只展示已知前提和缺少的属性。此提示不作为生成的回答计数或入库。"""
    q = re.sub(r"\s+","",session.turns[i]["q"])
    history, before = _history(session,i)
    prev,spoken = history[0][1:] if history else ("","")
    recent = " ".join(a for _,_,a in history[:2])
    if _CHANGE.search(q):
        return default
    if re.search(r"(?:偏|比较).{1,6}还是(?:偏|比较).{1,6}", q) and len(q)<=24:
        return "对方省略了比较的对象。可以先问「您指实现难度，还是单次运行的处理量？」再按刚才的例子回答。"
    if re.search(r"你(?:们)?对.{2,18}(?:了解|熟悉|掌握|接触)",q):
        return "这里问个人熟悉程度。先说明实际接触到哪一步，举一个能讲清的例子，再说哪些部分还没验证。"
    if re.search("现在|目前|此刻",q) and re.search("在哪里|在哪儿|在哪个城市|人在哪|人在哪里|所在城市",q):
        return "这里问本人当前所在的城市，籍贯、意向工作地和可以前往的地点不能替代当前位置"
    if re.search(r"offer|录用|岗位|职位",q,re.I) and re.search("更愿意|优先选|更倾向|怎么选|选哪",q):
        return "正在比较工作机会。上一个回答没有明确确认首选，请先说明自己的排序，再比较首个任务、团队支持和成长空间"
    if re.search(r"(?:可以|能否|方便|愿不愿意|愿意|接受)(?:来|到|去).{2,7}(?:是吗|吗|么|嘛|[？?])|(?:让你|安排你).{0,3}(?:到|去).{2,8}或者",q) and not re.search(
            "面试|公司|现场|学校|培训|部门|项目|参观|出差|展示|一下|介绍|讲讲",q):
        return "需要本人确认是否接受异地工作。首选城市、能去面试和能长期在当地工作要分开说明"
    if re.search("实习",prev+q) and re.search("联系|找的|介绍的|安排的|对接",q):
        if re.search("学校.{0,4}(?:要求|规定)|教学计划|必修|培养方案",spoken) and not _NEGATED.search(spoken):
            return "已说过学校有实习要求。这里追问谁联系了单位，请按事实补充联络方，校方要求不等于校方统一联系"
    if re.search(r"加班|强度|晚走|周末工作",q) and re.search(r"接受|可以吗|能来|愿意|行吗|适应",q):
        if re.search("频率|有预期|加班|晚走",spoken):
            return "刚才只谈到工作节奏或加班预期。这次需本人确认具体频率和时长能否接受，不清楚的先问结束时间与调休"
        return "请按实际情况说明能接受的加班频率、时段和边界，必要时先问平时与交付期的差别"
    if re.search("到岗|入职|报到",q) and re.search("多久|哪天|时间|几号|何时|什么时候|几天|最快",q):
        return "请按本人实际安排给出最早可到岗日期或收到通知后所需的准备时间，未确定时只说明时间范围"
    if re.search(r"期望薪|薪[资酬].{0,4}(?:多少|范围|预期)|待遇.{0,4}要求",q):
        return "先确认税前或税后、月薪或年薪，再由本人说明可接受的区间，不用历史报价代答"
    if re.search(r"现场|线下|面对面",q) and re.search("面试|三面|二面|复试|面谈",q+prev) and re.search("接受|能来|方便|可以",q):
        return "正在确认线下面试安排。先问清地点和日期，再由本人确认能否到场，入职意向不能代替行程确认"
    if re.search("报考|报的|考的",q) and re.search("学校|院校|大学|专业|哪个方向",q):
        return "请按本人实际报考顺序说明学校或专业，不用本科学校代替报考院校"
    if _EXAM.search(q) or (_EXAM.search(prev+spoken) and re.search("还考|继续考|再战|先就业|先找工作|工作了",q)):
        anchor = _last_spoken(history)
        if anchor and re.search("考研|备考|准备考试|备战研究生",anchor[2]) and _EMPLOY.search(q) and re.search(
                "因为|才|现在|目前|原因|为什么|年底|什么时候",q):
            return "刚才本人提到了备考。请分开说明过去备考的时间、何时开始求职和目前是否仍准备升学，不从对方猜测推断考试结果或今后选择"
        if re.search(r"考完|考得|考的|才开始|才投|找工作的原因",q) and (_EMPLOY.search(q) or "投" in q):
            return "对方在核对备考和开始求职的先后。请分别说明真实时间与求职动机，不把对方对考试结果的猜测当成事实"
        if re.search("再考|以后|今后|后面|继续|还会|考虑|不打算|就业|工作|再战|还考",q):
            if _EMPLOY.search(recent) and not _NEGATED.search(recent):
                return "刚才谈过求职安排。投过简历和是否继续升学是两个问题，请按本人当前计划说明优先顺序，不作长期承诺"
            return "请按本人现阶段计划说明就业与继续升学的取舍，曾经备考不能推出以后还会不会考"
        if re.search("几年|两年|一直|期间|准备|时间",q):
            return "只核对过去备考的阶段和时长，请本人确认起止时间，不推断分数或之后的选择"
    if re.search("网站|哪个平台|什么渠道|哪家",q) and re.search(
            "爬|取到|抓|获取|采集|拿到",q+spoken):
        if re.search("部分|一些|一批|几条",spoken):
            return "已说到取得部分信息。现在追问实际成功的来源，只报核实过的网站或渠道，别把计划接入的也算上"
    if re.search("爬|取到|抓取|获取",q) and re.search("部分|多少|一个都没|完全",q):
        return "这里要核对实际进展，请分别说明取到信息、字段解析和后续处理各做到了哪一步，不从整体失败推断零进展"
    if re.search("展示|演示|共享屏幕",q) and re.search("可以|能否|能不能|方便",q):
        return "请本人确认现在能否演示。能演示就用脱敏样本，不方便时说明当前进展并改讲操作流程"
    if re.search("认可|采纳|采用",q) and re.search("机构|商业|用户|有人|谁|外部",q):
        return "按已有评价或验收记录说明认可者与范围，区分学校评价、外部机构认可和真实用户采用"
    if re.search("比赛|参赛|竞赛",q+prev) and re.search("队长|队员|角色|身份|分工",q):
        return "按刚才提到的比赛逐项说明个人赛或团队赛和本人实际分工，未设队长时不硬套身份"
    if re.search("补考|重修",q):
        if re.search("挂过|没过|没考过|补考|重修",recent):
            return "已提过未通过的课程。这里要逐门确认后来是补考通过、重修还是其他结果，不能据前文自动回答都通过"
        return "请按成绩记录说明补考或重修的实际结果"
    if re.search("导师|老师",q) and re.search("项目|课题|题目|选题|毕设",q+prev):
        return "先确认课题由谁提出，再说明本人承担的部分，不能从技术分工推断课题来源"
    if re.search("亲戚|亲友|朋友",q) and re.search("有|在|当地",q):
        return "只说明本人愿意提供的亲友情况。如果关心异地安排，也可以直接讲到场或生活安排"
    if re.search("父母|家里|家人|家庭|你家",prev+q+before[-120:]):
        if re.search("几个|多少|孩子|兄弟|姐妹",q):
            return "由本人决定是否说明家庭成员情况，不补充姓名或其他无关信息"
        if re.search("期望|希望|期待|想法|意见|怎么说|说要|愿望",q):
            if re.search(r"没.{0,8}(?:跟我说|提过|明确|说过)"," ".join(a for _,_,a in history[:4])):
                return "刚才已说明没有明确提过要求，可接着区分是否聊过、有没有指定方向。听清后再答，不替家人作判断"
            return "只说家人明确表达过的意见，未谈过的内容不推测"
        if re.search("他|她",q) and re.search("做什么|工作|职业|干什么",q):
            return "先确认对方指哪位家人，只说明愿意透露的职业大类"
    if re.search(r"SV|SystemVerilog",q,re.I) and re.search("学过|用过|熟悉|接触",q) and re.search(
            r"Verilog|RTL|FPGA|HDL",prev+spoken+session.job,re.I):
        return "先区分 Verilog 和 SystemVerilog，再由本人说明是了解语法、做过练习还是实际用于验证"
    if history and "项目" in history[0][1] and re.fullmatch(
            r"(?:是|适|试)?(?:[客课刻][设色舍]|课程设计)(?:是|施)?吗[？?。]*",q):
        target = re.search(r"第[一二两三四五六七八九十0-9]+个项目", history[0][1])
        return "在确认"+(target[0] if target else "刚才的项目")+"是否属于课程设计。请按项目来源说明，不从使用的开发板推断"
    if re.search(r"FPGA|HDL|Verilog|数字电路", session.job, re.I) and re.fullmatch(
            r"(?:你|您)会[给俾比维对][老洛捞][一二]个吗[？?。]*",q):
        return "语言名听不清，结合硬件描述语言语境，建议先确认对方问的是不是 Verilog"
    if re.search("城市|哪个地方|在哪里|哪里",q) and re.search("面试|机会|面到|二面|三面|复试|终面|三面",recent):
        if re.search("二面|三面|终面|复试",recent):
            return "已接上刚才的面试进度，这次要补的是对应机会所在的城市。请按实际情况说，不必报公司名"
    if re.search(r"什么AI|哪.{0,5}(?:模型|工具|AI)",q,re.I) and re.search("AI|模型",recent,re.I):
        if re.search(r"编程|开发|软件|代码|设计",spoken):
            return "刚才已谈到开发中使用 AI。这里补本人能核实的工具名称，再对应一个具体环节，别混淆编程助手和底层模型"
        return "刚才讲的是 AI 的使用场景。这里先报自己能确认的工具名称，再补一个使用环节，不猜具体版本"
    if re.search(r"用.{0,8}(?:AI|人工智能|大模型)|(?:AI|人工智能|大模型).{0,8}用过",q,re.I) and re.search(
            "有|吗|没有|是否|用过",q):
        return "请本人先确认是否用过。若用过，选一个具体任务，说明哪个环节交给工具、结果怎么由自己核对"
    if re.search("哪里|哪儿|渠道|来源",q) and re.search("哪里|哪儿|渠道|来源",prev) and not _FILL.sub("",spoken).strip("等一下我想"):
        return "对方可能在重问上一个来源问题，先听完整再核对具体渠道，不重复生成前一条回答"
    if _AREA.search(q) and re.search("投简历|投递|投了|投过|申请|应聘",q):
        if re.search("成长|提升|发展|机会",spoken):
            return "刚才已说到重视成长机会。现在要补实际投递过的城市，请本人确认，不把意向城市或现住地代入"
        return "只列自己实际投递过的城市，不混入现住地或尚未投递的意向地点"
    if re.search("面试|机会",q) and re.search("后期|流程|后面|终面|二面|进展",q):
        return "请确认其他机会目前最靠后的真实阶段，区分已安排下一轮、已完成面试和已收到录用通知"
    if re.search(r"愿意|想做|想去|想从事|还看|考虑",q) and re.search("领域|方向|岗位",q):
        return "这里问求职方向。先说本人真实首选，再说明考虑其他方向的条件，项目经历本身不能证明偏好"
    if re.search("什么时[候间]毕业|哪年毕业",q) and not session.resume:
        return "本场没有绑定简历，毕业年月请按本人情况回答"
    if re.search("实习",q) and re.search("学校|自己找|联系|安排",q):
        return "正在追问实习机会的来源。区分学校安排、统一联系和自己投递，不能从岗位职责推断"
    if re.search("城市|工作地点|在哪里|哪儿工作",q) and re.search("城市|工作|岗位",before+q):
        return "请区分目前所在地、投过简历的城市和愿意工作的城市，只回答这次问到的那一项"
    return default
