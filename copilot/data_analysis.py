"""按当前追问选择电价数据分析示例。只使用截至本轮的题目条件。"""
import re


_PRICE = re.compile(r"电价|出清价")
_RENEWABLE = re.compile(r"风光|风电.{0,12}光伏|光伏.{0,12}风电")
_PITFALL = re.compile(r"注意(?:什么|事项|哪些)|踩坑|哪些坑|风险点")
_PROCESS = re.compile(r"流程|具体怎么做|步骤|怎么落地|用.{0,5}方式去?分析")
_ANGLE = re.compile(r"角度|维度|分析思路|如何分析|怎么分析|分析哪些")
_PREDICT = re.compile(r"(?:拿|用|做|目标|目的|想|为了).{0,24}(?:预测电价|电价预测|预测出清价)")
_SWITCH = re.compile(r"换(?:个|一|到)|下一题|另外一|实习|做过|项目|简历|写代码|写个程序|SQL|Python", re.I)
_FOLLOW_PREFIX = re.compile(
    r"(?:[那这再也还有是你我的哪会要请，, ]|什么|以及|可能|需要|具体|哪些|整个|上面|刚才|"
    r"这两份|分析|数据|处理|过程|CSV|怎么|如何)*", re.I)


def _power_table(question):
    return (_PRICE.search(question) and _RENEWABLE.search(question)
            and re.search(r"用电|负荷", question)
            and re.search(r"数据|表格|文件|CSV|Excel", question, re.I))


def _context(turns, index):
    """短追问只承接连续的同一组数据。遇到另一份资料或换题立即结束。"""
    for pos in range(index, max(index - 6, -1), -1):
        question = turns[pos]["q"]
        if _SWITCH.search(question):
            return ""
        if _power_table(question):
            return question
        if re.search(r"另一份|其他数据|新文件|电压预测|需确认对象", question):
            return ""
        if _RENEWABLE.search(question) or _PRICE.search(question):
            continue
        # 泛指的“有哪些坑”可回接本例，带新主语的“数据库迁移有哪些坑”不接。
        intent = _PITFALL.search(question) or _PROCESS.search(question) or _ANGLE.search(question)
        if not intent or not _FOLLOW_PREFIX.fullmatch(question[:intent.start()]):
            return ""
    return ""


def analysis_reference(session, index) -> tuple[str, str] | None:
    """为电价、负荷和风光出力数据提供本轮分析方法，避免推断数据结果。"""
    if not 0 <= index < len(session.turns):
        return None
    question = session.turns[index]["q"]
    if (re.search(r"电价预测.{0,8}(?:方法|思路|怎么做)", question)
            and not _SWITCH.search(question)
            and any(_power_table(item["q"]) for item in session.turns[max(0,index-6):index])
            and any(_PREDICT.search(item["q"]) for item in session.turns[max(0,index-2):index])):
        return (
            "我会先做一个分时段的回归模型，用历史同一时段电价、星期和发布时能拿到的负荷预测来估计价格。"
            "如果净负荷一过某个区间价格就突然升高，再试树模型捕捉这个拐点。"
            "两种模型放到相同的后续日期上比较，单独检查高价时段有没有被系统性低估。",
            "【本机技术参考 · 预测模型选择】\n按前面讨论的出清数据举例，负荷预测是可选输入。")
    anchor = _context(session.turns, index)
    if not anchor:
        return None
    if _PREDICT.search(question) and not re.search(r"哪些方法|方法有|模型|做过", question):
        label = "预测目标和回测"
        answer = (
            "可以把电价预测作为下一步。先用上周同一时段的价格作基准，再看加入负荷和风光预测值后，"
            "按日期往后滚动测试，平均绝对误差能降多少。若表里只有事后实测值，就只能用已经公布的历史值，"
            "不能提前用明天的实际出力。"
        )
    elif _PITFALL.search(question):
        label = "核验数据口径"
        step = re.search(r"(?:[0-9]+|[零一二两三四五六七八九十百]+)分钟", anchor)
        offset = step.group() if step else "一个出清时段"
        answer = (
            f"我会抽一个时段核对时间戳。如果价格记起点、负荷记终点，直接按时间合并就可能错开{offset}。"
            "还要看用电列是平均功率还是区间电量，兆瓦时要除以区间小时数才是平均兆瓦。"
            "最后检查每个时段有没有重复行，防止合并时把同一笔数据算了多次。"
        )
    elif _PROCESS.search(question) and not _ANGLE.search(question):
        label = "从明细表定位异常价差"
        answer = (
            "我会按交易日和出清时段把价格、负荷、风电和光伏合成一行。"
            "每个时段取过去同类日的中位价作参照，用当天价格减去它，按价差绝对值排序。"
            "挑出偏差最大的一段，画出前后几档的负荷和风光出力，看看是用电突增、出力回落，还是两者都解释不了。"
        )
    elif _ANGLE.search(question):
        label = "电价与净负荷的关系"
        answer = (
            "我想先回答两个问题。高价通常集中在哪些时段？我会按出清时段画电价分布，比较工作日和周末。"
            "高价更接近用电高峰，还是风光出力回落的时候？我会用同一口径的总负荷减掉风电和光伏出力，"
            "得到净负荷，把它和总负荷、电价画在同一条时间轴上比较峰值位置。"
        )
    else:
        return None
    return answer, f"【本机技术参考 · {label}】\n根据题面中的电价、用电与风光出力字段拟定分析方案，未读取实际数据文件。"
