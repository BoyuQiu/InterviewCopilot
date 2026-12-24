"""用本场已经说过的话组织追问草稿。口述只用于当前会话，不进入个人资料库。"""
from dataclasses import dataclass
import re


@dataclass(frozen=True)
class Draft:
    label: str
    text: str
    source: str
    excerpt: str = ""
    anchor: str = ""
    material: str = ""
    review: tuple = ()
    focus: str = ""


_TRAITS = re.compile(r"(?:自己|你|个人|本人).{0,12}(?:优缺点|缺点|短板|短处|优势.{0,6}不足|需要改进的地方)")
_CAUSE = re.compile(r"为什么|什么原因|怎么回事|原因是什么|怎么改善|如何改进|怎么克服")
_FAILURE = re.compile(r"失败.{0,8}经历|经历.{0,12}失败|付出.{0,30}(?:失败|不满意|没有令你满意)|挫折经历")
_INTERESTS = re.compile(r"兴趣爱好|平时.{0,8}爱好|业余.{0,8}喜欢|兴趣.{0,15}关系")
_CHOICE = re.compile(r"(?:找工作|择业|求职|选工作).{0,28}(?:排序|怎么排|最看重|最在意)")
_STUDY = re.compile(r"考研|备考(?!研|公)|考公|备战.{0,6}考试")
_PERSISTENCE = re.compile(r"持之以恒|长期.{0,12}(?:坚持|专注)|坚持不下去|持续.{0,10}专注")
_PRESSURE = re.compile(r"压力.{0,8}(?:大|重)|得失心|太在意结果")
_HOBBIES = re.compile(r"乒乓球|足球|篮球|羽毛球|跑步|游泳|骑行|健身|爬山|网球|排球|博物馆|美术馆|演唱会|音乐会|摄影|阅读|看书|动漫|游戏")
_NEGATIVE = re.compile(r"不喜欢|不爱|从不|不是我|没兴趣|不感兴趣|不怎么|不踢|不打|不看|没去过")


def _interests(answer):
    items = []
    for clause in re.split(r"[，,。！!?？\n]", answer):
        if not _NEGATIVE.search(clause):
            items.extend(_HOBBIES.findall(clause))
    return list(dict.fromkeys(items))


def _previous_topic(turns, index, pattern):
    # 回看相邻语义主题，空的同义复述可以跳过一轮。
    for turn in reversed(turns[max(0, index-2):index]):
        if pattern.search(turn["q"]):
            return True
        if turn.get("answer", "").strip():
            break
    return False


def voice_draft(session, index, *, include_current=False):
    if not 0 <= index < len(session.turns):
        return None
    turns = session.turns
    q = turns[index]["q"]
    stop = index + int(include_current)
    spoken = [(pos, t["answer"].strip()) for pos, t in enumerate(turns[:stop]) if t.get("answer", "").strip()]
    if re.search(r"你.{0,6}(?:想|准备|打算).{0,6}找哪年的?工作", q):
        return Draft("转写疑点 · 先澄清", "您是想问我倾向在哪个城市工作，还是想确认求职的时间？",
                     "原词可能是时间，也可能是地点。保留原转写，不代替本人确定城市或入职时间。")
    if not spoken:
        return None
    current = turns[index].get("answer", "") if include_current else ""
    previous = turns[index - 1].get("answer", "") if index else ""

    def evidence(pattern, *, recent=3, limit=3):
        rows = []
        for pos, answer in reversed(spoken):
            if index-pos > recent:
                break
            for line in reversed(answer.splitlines()):
                found = re.search(pattern, line)
                if found:
                    rows.append((pos, line[max(0, found.start()-45):found.end()+55]))
                    if len(rows) >= limit:
                        return rows[::-1]
        return rows[::-1]

    def draft(text, rows=(), *, sample=False):
        label = "可选表达 · 练习示例" if sample else "本场自述 · 口述草稿"
        sources = [f"第{pos+1}题 · {turns[pos].get('at', '')}　{line}" for pos, line in rows]
        note = "示例中的选择和改进建议请按本人情况取舍。" if sample else "仅根据本场已说内容整理，可能含转写误差。"
        return Draft(label, text, "\n".join([f"【{label}】", note, *dict.fromkeys(sources)]))

    if (index and re.fullmatch(r"还有吗[？?。]*", q) and "一页纸" in turns[index-1]["q"]
            and re.search(r"一张纸|列出来|放不下|太多", previous)):
        return draft("还有一个难点是，读者可能拿着这一页直接做决定，却没有人在旁边解释。"
                     "所以我会保留适用范围、例外条件和文件出处。比如各地区口径不同，就单列会改变结论的地区，"
                     "把其他明细放在可追溯的附表里。", evidence(r"一张纸|列出来|放不下|太多", recent=1), sample=True)

    if re.search(r"换个话题|另一道题|下一个问题|下一题", q):
        return None
    if _CAUSE.search(q) and _previous_topic(turns, index, _TRAITS) and not re.search(
            r"另一个|协议|算法|电价|数据|代码|项目|芯片|电路|程序|驱动|接口", q):
        rows = evidence(_PERSISTENCE, recent=2)
        if rows and re.search(r"中断|调剂|做点别的|换.{0,4}事情|分心", previous+current) and not re.search(r"从不|不会中断|没有.{0,5}问题", previous+current):
            return draft("我前面说的困难主要出现在周期很长、一直做同一件事的时候。"
                         "我有时需要换个任务，再回到原来的事情上。一个可能的原因是中途很难看到进展。"
                         "为了减少重新进入状态的时间，"
                         "我会在切换前记下卡在哪里、下一步要验证什么，回来就从这个点接着做。", rows)

    if _TRAITS.search(q) and not re.search(r"方案|协议|架构|设计模式|组件|算法|芯片|框架|语言|接口", q):
        if _PERSISTENCE.search(current) and re.search(r"学习|动手|实践", current):
            rows = evidence(r"学习|动手|实践|应用|反馈|持之以恒|专注", recent=0, limit=5)
            return draft("我比较擅长把学到的东西拿来试，遇到问题就调试、总结，再把结果用到下一轮。"
                         "我的短板是长时间只做同一件事时，专注容易断。我会把长任务拆成几个可以单独验收的小目标。", rows)
        rows = evidence(r"官网|原始文件|文件.{0,8}版本|核对|对照", recent=5)
        if rows and evidence(r"一页|一张纸|篇幅", recent=4) and evidence(r"政策|文件", recent=5):
            return draft("拿刚才的一页纸汇报来说，我会想到去找原始文件，把出处核对清楚。"
                         "但我起初想把每项重要的数据都放进去，容易挤掉结论。再做一次，我会先写读者要做的决定，正文只留会改变这个决定的数据。",
                         rows + evidence(r"一页|一张纸", recent=4), sample=True)

    if _CHOICE.search(q):
        if re.search(r"第一个.{0,12}个人发展", current) and re.search(r"第二个.{0,18}城市", current, re.S) and re.search(r"第三个.{0,18}待遇", current, re.S):
            return draft("我把个人发展放第一，看能不能学到东西、逐步承担更完整的工作。第二是城市，既影响发展机会，也影响业余生活。"
                         "第三是整体待遇，我会一起看团队氛围、工资和保障。", evidence(r"个人发展|城市|待遇|氛围|工资", recent=0, limit=6))
        return draft("如果让我在两个岗位之间选，我会先看半年后能独立做成什么，再看团队里遇到问题有没有人给具体反馈，最后看收入和生活成本是否匹配。"
                     "比如待遇接近时，能让我完整做完一个项目、看到结果的岗位更吸引我。", sample=True)

    if _INTERESTS.search(q):
        contrast = re.search(r"关系|矛盾|刚才|前面", q)
        groups = [(pos, _interests(answer)) for pos, answer in spoken
                  if index-pos <= 3 and (not contrast or pos < index)]
        groups = [(pos, names) for pos, names in groups if names]
        if groups:
            _, latest = groups[-1]
            focus = "、".join(latest[:2])
            rows = evidence(_HOBBIES, limit=10)
            if contrast and len(groups) > 1:
                earlier = [name for name in groups[-2][1] if name not in latest and name in q]
                if earlier and "城市" in turns[groups[-2][0]]["answer"] and all(name in ("演唱会","博物馆","音乐会","美术馆") for name in earlier):
                    return draft(f"我把刚才的问题理解成了平时经常做什么，所以先说了{focus}。前面提到{'、'.join(earlier)}，"
                                 "是在说我为什么看重城市提供的文化活动。有感兴趣的展览或演出时，我也想去看。", rows)
                if earlier:
                    return draft(f"我前后提到的兴趣包括{'、'.join(earlier)}和{focus}。刚才回答时我只举了其中一部分。", rows)
            if current and "乒乓球" in latest and re.search(r"朋友.{0,15}乒乓球", current):
                return draft(f"平时我喜欢{focus}。比如打乒乓球，我会约朋友一起去球馆打。", rows)
            return draft(f"我对{focus}比较感兴趣。" + ("刚才说到城市时我也提过，周末能有这些活动可以选，对我挺有吸引力的。"
                         if "城市" in previous and not current else ""), rows)

    if _FAILURE.search(q):
        for pos, answer in reversed(spoken):
            subject = _STUDY.search(answer)
            if not subject or re.search(r"朋友|同学|同事|别人|举例|假如|如果|没有考研|没有备考", answer):
                continue
            if not re.search(r"没考上|不理想|没通过|没上岸|没达到预期", answer):
                continue
            rows = evidence(r"考研|备考|考公|不理想|没考上|压力|专注", recent=index-pos, limit=6)
            duration = re.search(r"(?<![零一二三四五六七八九十0-9])([一二两三四五六七八九十1-9])年.{0,5}(?:准备|备考)", answer)
            effort = f"我花了{duration[1]}年准备，" if duration else ""
            if _PERSISTENCE.search(answer) and _PRESSURE.search(answer):
                attempts = re.search(r"考([两三四五六七八九\d]+次)没考上", answer)
                outcome = f"我考了{attempts[1]}，都没考上。" if attempts else "结果没达到预期。"
                return draft(f"我想讲{subject.group()}。{outcome}我当时把这次考试看得很重，压力很大，"
                             "又很难在漫长的准备期里一直保持专注。再做类似的事，我会把目标拆到每周，"
                             "每次用一套限时练习检查进步，尽早发现复习方法哪里需要改。", rows)
            return draft(f"我想讲{subject.group()}这件事。{effort}结果没有达到预期。"
                         "回头看，我会把投入时间和实际进步分开看。以后遇到这种长周期目标，我会定期用限时练习检查薄弱项，再决定下一阶段怎么分配时间。", rows)

    if re.search(r"一战|二战|第一次.{0,10}投入|备考.{0,8}时间", q):
        answers = " ".join(answer for pos, answer in spoken if index-pos <= 3)
        if not _STUDY.search(answers):
            return None
        rows = evidence(r"考研|备考|一战|二战|压力|专注|得失心", limit=6)
        timing = re.search(r"一战.{0,5}(全年|一年|半年|[一二两三四五六七八九十\d]+个月).{0,5}二战.{0,5}(全年|一年|半年|[一二两三四五六七八九十\d]+个月)", answers)
        comparison = f"按我刚才说的，一战是{timing[1]}，二战是{timing[2]}。" if timing else ""
        if re.search(r"复盘|原因|反思", q) and _PERSISTENCE.search(answers) and _PRESSURE.search(answers):
            return draft(comparison + "我觉得还有两点影响。长时间集中在同一个目标上，我的专注有起伏；同时我太看重最后的结果，心理压力也大。"
                         "如果再准备，我会每周看限时练习的错题有没有减少，用这个判断要调整哪一块。", rows)
        if re.search(r"时间|投入", q) and _PRESSURE.search(answers) and _PERSISTENCE.search(answers):
            return draft(comparison + "我前面想表达的是，备考周期一长，压力就会影响我持续专注。"
                         "准备了多久和每天能保持多少有效学习时间，是两个不同的问题。", rows)

    if re.search(r"电力交易.{0,16}(?:接触|了解|参与)", q):
        rows = evidence(r"电力网|电路|电力系统", recent=index)
        if rows:
            subjects = list(dict.fromkeys(word for _, line in rows for word in re.findall(r"电力网|电路|电力系统", line)))
            return draft(f"前面提到过{'和'.join(subjects)}。拿用电来说，可以先看负荷随时间怎么变，"
                         "换到交易场景，还要把每个时段的用电量跟合约量、结算价对应起来，才能解释电费为什么变化。", rows, sample=True)
    if "需确认对象" in q and re.search(r"实习|项目", q):
        return draft("我先确认一下，您问的是刚才出清价格的预测，还是电网节点的电压预测？这两个任务的目标量不同，"
                     "前一个看价格与负荷、风光出力的关系，后一个还需要电网运行数据。", sample=True)
    # 其他行为题的追问交给当前路由的模型整理，避免把不同人的回答套成同一段经历。
    if index and not re.search(r"换个|另一个|不说这个|家庭|公司名|薪资|工资|加班|入职|具体地址|电话", q):
        # 允许面试官中间用一两个短句重述。拿最近有具体内容的本人终稿，不能把上次模型建议当作自述。
        for pos, answer in reversed(spoken):
            if pos == index:
                continue
            if index-pos > 3:
                break
            if len(re.sub(r"[\W嗯啊呃]", "", answer)) < 10:
                continue
            anchor = turns[pos]["q"]
            scenario = re.search(r"(?:假设|假如|如果).{1,26}(?:怎么做|准备怎么|会怎么|想知道什么)", q)
            follow = re.search(r"下一步|接下来.{0,8}思路|什么技术手段|有什么原型|有没有什么原型|怎么提高|提高.{0,6}效率|怎么推进", q)
            if ((scenario or follow) and re.search(r"软件|调试|开发|流程|设计|方案|项目|模型|技术|目标|信息|程序|数据|业务", answer)
                    and not re.search(r"协议|电路|接口|算法|什么是|区别|举个例子|个人信息|名单|联系方式", q)):
                excerpt = re.sub(r"[\w.+-]+@[\w.-]+|1\d{10}|https?://\S+", "", answer[-280:]).strip()
                return Draft("练习示例 · 方案追问", "", f"【本场自述 · 第{pos+1}题】\n{excerpt}", excerpt,
                             anchor[:150])
            break
    if index and len(previous.strip()) >= 8 and re.search(
            r"原因|为什么|怎么(?:办|做|改|解决|调整|处理)|如何|具体说|举个例子|再来一次|复盘|学到什么|还有吗", q):
        anchor = turns[index-1]["q"]
        if any(pattern.search(anchor) for pattern in (_TRAITS, _INTERESTS, _FAILURE, _CHOICE)) and not re.search(
                r"下一题|另外|换个|再问|代码|协议|接口|算法|电价|项目|课程|面试公司", q):
            excerpt = previous if len(previous) <= 500 else previous[:180] + "…" + previous[-300:]
            return Draft("本场自述 · 追问整理", "", f"【本场自述 · 第{index}题】\n{excerpt}", excerpt)
    return None
