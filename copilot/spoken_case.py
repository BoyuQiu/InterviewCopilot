"""跨语音分段保留案例题的条件。各实例仅服务一次面试。"""
import re
from decimal import Decimal

UNCERTAIN_TARGET = "预测（上文讨论电价，转写为电压，需确认对象）"


def resolves_prediction(turn, question):
    """只合并刚才待澄清的原题，保留已经提交的回答。"""
    original = turn.get("q", "")
    return (UNCERTAIN_TARGET in original and original.replace(UNCERTAIN_TARGET, "电价预测") == question
            and not any(turn.get(key) for key in ("short", "detail", "more", "extra")))


class SpokenCase:
    def __init__(self):
        self.kind = ""
        self.parts = []
        self.at = float("-inf")
        self.disputed = ""
        self.disputed_at = float("-inf")
        self.confirmed_at = float("-inf")
        self.price_at = float("-inf")
        self.last_bill = ""
        self.bill_at = float("-inf")
        self.last_focus = ""

    def candidate(self, text, now):
        if self.disputed and now-self.disputed_at <= 30 and re.search(r"电价预测.{0,5}(?:是吧|对吗|是吗)", text):
            self.confirmed_at = now

    def receive(self, text, now):
        if self.disputed and now-self.confirmed_at < 8 and re.fullmatch(r"(?:对|对的|没错|是的)[。！! ]*", text):
            question = self.disputed.replace("电压预测", "电价预测")
            self.disputed = ""
            self.confirmed_at = float("-inf")
            return question
        if self.disputed:
            self.disputed = ""
            self.confirmed_at = float("-inf")
        if now - self.at > 75:
            self.kind = ""
        if re.search(r"电价|出清价|风光.{0,20}(?:价格|需求)|用电负荷", text):
            self.price_at = now
        if now - self.price_at < 120 and "电压预测" in text and not re.search(r"电网|电路|电压波动|节点", text):
            self.disputed = text
            self.disputed_at = now
            text = text.replace("电压预测", UNCERTAIN_TARGET)
        if re.search(r"(?:假设|月度计划|计划用电量).{0,28}(?:用电|兆瓦时|兆啊时|MWh)", text, re.I):
            self.kind, self.parts = "账单", []
            self.last_bill = ""
        elif re.search(r"(?:给|有).{0,12}(?:CSV|两份数据)", text, re.I):
            self.kind, self.parts = "数据", []
            self.last_bill = ""
        if not self.kind:
            if self.last_bill and now-self.bill_at < 90 and re.fullmatch(r"[零一二三四五六七八九十百千万]+多少[。？?]*", text):
                return ""
            if self.last_bill and now - self.bill_at < 90 and re.search(r"除一下.{0,10}用电量|度电单价|计算公式.{0,10}计算过程", text):
                focus = "过程" if "计算过程" in text else "分母"
                if focus == self.last_focus:
                    return ""
                self.last_focus = focus
                return self.last_bill + " 本轮追问：" + text.rstrip("。") + "？"
            if re.search(r"换个|下一个|数据分析|另外一题", text):
                self.last_bill = ""
            return text
        if self.kind == "账单":
            text = re.sub(r"兆(?:啊时|安时|二时|二十)", "兆瓦时", text)
            text = text.replace("中让器合约", "中长期合约").replace("店价成本", "电价成本")
            end = re.search(r"(?:电价|均价|成本).{0,10}(?:多少|怎么[算求])", text)
            relevant = re.search(r"用电|兆瓦时|合约|现货|计划|实际|单价|电价|元每|百分之|合同", text)
        else:
            end = re.search(r"哪些角度|流程.{0,10}怎么做|如何分析|怎么分析|从哪.{0,4}入手|分析思路", text)
            relevant = re.search(r"CSV|出清|用电|发电|风电|光伏|分钟|数据|角度", text, re.I)
        # 条件收集只能延迟陈述句。其他领域的 CSV 等技术问题保留原问法。
        if not end and re.search(r"怎么|如何|什么|为何|哪些|哪种|多少|能否|是否|[吗呢][。？?]*$", text):
            if not re.search(r"这部分有问题吗", text):
                self.kind = ""
                if relevant and self.parts:
                    self.parts.append(text)
                    return " ".join(self.parts)
                return text
        if end or relevant:
            self.at = now
            self.parts = (self.parts + [text])[-16:]
            if end:
                if self.kind == "账单":
                    self.last_bill = " ".join(self.parts)
                    self.bill_at = now
                    self.last_focus = ""
                self.kind = ""
                return " ".join(self.parts)
            return ""
        if re.search(r"这部分有问题吗|算一下他的这个|^(?:或者说锁定|交易|最后他的|的这个单价去)[。 ]*$", text):
            return ""
        if re.search(r"为什么|介绍|下一个|换个|如何|怎么|[？?]", text):
            self.kind = ""
        return text


_NUM = r"[零一二两三四五六七八九十百千\d.]+"


def _number(s):
    if re.fullmatch(r"\d+(?:\.\d+)?", s):
        return Decimal(s)
    total = digit = 0
    for ch in s.replace("两", "二"):
        if ch in "十百千":
            total += (digit or 1) * {"十": 10, "百": 100, "千": 1000}[ch]
            digit = 0
        else:
            digit = "零一二三四五六七八九".index(ch)
    return Decimal(total + digit)


def settlement(question):
    """仅核算明确给出的两档、单月、按计划购买合约的简化电费题。"""
    if not re.search(r"合约|合同", question) or not re.search(r"现货", question):
        return ""
    if re.search(r"[-负]|万元|千元|万兆瓦时", question):
        return ""
    amounts = re.findall(f"({_NUM})\\s*(?:兆瓦时|MWh)", question, re.I)
    prices = re.findall(f"({_NUM})\\s*元(?:每|/)(?:兆瓦时|MWh)", question, re.I)
    ratio = re.findall(f"百分之({_NUM})|({_NUM})[%％]", question)
    if len(amounts) != 2 or len(prices) != 2 or len(ratio) != 1 or not re.search(r"实际用电", question):
        return ""
    if not re.search(r"(?:假设|计划).*?用电.*?(?:合约|合同).*?实际用电.*?现货", question):
        return ""
    if re.search(r"输配|税|折扣|偏差考核|另外收|分时|阶梯|手续费", question):
        return ""
    try:
        plan, actual = map(_number, amounts)
        contract, spot = map(_number, prices)
        fraction = _number(next(x for x in ratio[0] if x)) / 100
    except (ValueError, ArithmeticError):
        return ""
    bought = plan * fraction
    if not (0 <= fraction <= 1 and actual > 0 and actual >= bought):
        return ""
    rest = actual - bought
    fee = bought * contract + rest * spot
    if "本轮追问" in question and "计算过程" in question.split("本轮追问")[-1]:
        return (f"我的公式是平均电价＝（合约电费＋现货电费）÷ 实际电量。合约按计划锁定 {bought} 兆瓦时，"
                f"现货补 {rest} 兆瓦时，代入就是（{bought} × {contract} ＋ {rest} × {spot}）÷ {actual} ≈ {fee/actual:.2f} 元/兆瓦时。")
    if "本轮追问" in question:
        return f"{fee} 元是整月电费。用它除以实际用电量 {actual} 兆瓦时，平均电价约为 {fee/actual:.2f} 元/兆瓦时，折合 {fee/actual/1000:.4f} 元/度。"
    return (f"合约电量按计划算，{plan} × {fraction} = {bought} 兆瓦时。实际用了 {actual} 兆瓦时，剩下 {rest} 兆瓦时按现货价结算。"
            f"总电费为 {bought} × {contract} + {rest} × {spot} = {fee} 元。"
            f"实际平均电价为 {fee} ÷ {actual} ≈ {fee/actual:.2f} 元/兆瓦时，即 {fee/actual/1000:.4f} 元/度。")


def wind_price_answer(q):
    if not re.search(r"风光|风电.{0,6}光伏|风光发电", q):
        return ""
    if re.search(r"需求.{0,4}多|负荷.{0,4}高", q) and "发的多" in q:
        return "有这种可能。先把同一时段、相近总负荷的样本放在一起，再比较高低风光出力时的出清价。如果组内价差消失，原来的相关性很可能混入了负荷或时段变化。我还会用净负荷（总负荷减风光出力）复核，单凭两列同涨同跌不能断定因果。"
    if re.search(r"发电.{0,22}(?:价格|电价).{0,5}降", q) and re.search(r"原因|为什么", q):
        return "假设负荷、外送和网络约束相近，风光出力增加时，需要由其他机组满足的净负荷会下降。若原先定价的高报价机组退出，日前出清价就可能下降。如果边际机组没变，或断面受限，价格也可能不变。"
    return ""
