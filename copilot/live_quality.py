"""实时采集后的领域纠错与自动回答边界。

ASR、判题、检索和生成共用这一层轻量规则：只统一明确的已知误听与口语写法，
不把猜测当成用户事实。纠错后的转写供界面核对并用于检测、检索和提示；不保存
原始音频。"""
from __future__ import annotations

import re


_FPGA = re.compile(
    r"FPGA|Verilog|SystemVerilog|VHDL|Vivado|Zynq|Xilinx|Intel\s*Quartus|Vitis|"
    r"数字IC|数字芯片|硬件工程师|芯片设计|可编程逻辑|逻辑开发",
    re.I,
)
_HARDWARE = re.compile(
    r"FPGA|Verilog|SystemVerilog|VHDL|Vivado|Zynq|Xilinx|RTL|AXI|DDR|DMA|PLL|FCLK|"
    r"UART|USART|SPI|I2C|IIC|CAN|STM32|MCU|ARM|ADC|DAC|PWM|GPIO|JTAG|ILA|BRAM|"
    r"LUT|DSP|SRAM|FIFO|PCB|RTOS|FreeRTOS|Unix|Linux|芯片|硬件|嵌入式|板卡|开发板|"
    r"电路|引脚|寄存器|总线|时钟|时序|复位|中断|串口|外设|控制器|逻辑|比特流|综合|布线|"
    r"通信|通讯|红外|温漂|成像|传感器|探测器|差分|RS[- ]?485|处理器|架构|产品算法|微波|无线|"
    r"信号线|半双|全双|定点化|浮点|噪声|[行刑]机造声|黑体|测温|标定|热成[相象]|现场可编",
    re.I,
)


def _has_fpga_context(text: str, domain: str) -> bool:
    return bool(_FPGA.search(f"{domain} {text}"))


def _has_hardware_context(text: str, domain: str) -> bool:
    return bool(_HARDWARE.search(f"{domain} {text}"))


# 仅在硬件/FPGA语境中执行的误听修复。左边是观察到的识别形态，右边是规范术语。
_FPGA_PATTERNS = (
    # FPGA 被读成中文/英文混合时的常见形态；单独的 IP（知识产权/网际协议）不替换。
    (re.compile(r"(?<![A-Za-z0-9])I\s*P\s*[GJ](?![A-Za-z0-9])", re.I), "FPGA"),
    (re.compile(r"(?<![A-Za-z0-9])I\s*P\s*G(?=[\u4e00-\u9fff])", re.I), "FPGA"),
    (re.compile(r"(?<![A-Za-z0-9])I\s*P\s*机"), "FPGA"),
    (re.compile(r"(?<![A-Za-z0-9])IPJ(?![A-Za-z0-9])", re.I), "FPGA"),
    (re.compile(r"(?<![A-Za-z0-9])F\s*P\s*D(?![A-Za-z0-9])", re.I), "FPGA"),
    (re.compile(r"(?<![A-Za-z0-9])F\s*P\s*[GJ](?![A-Za-z0-9])", re.I), "FPGA"),
    (re.compile(r"(?<![A-Za-z0-9])V\s*E\s*R\s*I\s*L\s*O\s*G(?![A-Za-z0-9])", re.I), "Verilog"),
)


def _repair_hardware(text: str, fpga: bool) -> str:
    if re.search(r"架构|处理器|开发板|平台|芯片|FPGA", text, re.I):
        text = re.sub(r"(?<![A-Za-z0-9])ZINK(?![A-Za-z0-9])", "Zynq", text, flags=re.I)
        text = re.sub(r"为挖豆|维瓦多|维瓦豆", "Vivado", text)
        if "Vivado" in text or "Zynq" in text:
            text = re.sub(r"(?<![A-Za-z0-9])M\s*P\s*G\s*A(?![A-Za-z0-9])", "FPGA", text, flags=re.I)
    text = re.sub(r"(?:潜入|切入)式(?=软件|硬件|开发|系统)", "嵌入式", text)
    text = re.sub(r"(软件(?:和|与|跟|、))硬届", r"\1硬件", text)
    text = re.sub(r"开发版(?=.{0,15}(?:FPGA|赛[林灵]思|赛林斯|Xilinx|STM32))", "开发板", text, flags=re.I)
    text = re.sub(r"赛林斯|赛林思", "赛灵思", text)
    text = re.sub(r"(?<![A-Za-z0-9])R\s*S\s*[-－]?\s*(?:4\s*8\s*5|四八五)(?![0-9])", "RS-485", text, flags=re.I)
    if re.search(r"接口|通信|通讯|总线|协议|差分|几根线", text):
        # 只归一明确使用在接口名称位置的数字；避免把电压、数额或器件数量改成型号。
        text = re.sub(
            r"(?<![-\d一二三四五六七八九十百千])(?:485|四八五)(?=\s*(?:(?:的|这个|这种|那个|是)\s*){0,2}"
            r"(?:串口|接口|总线|协议|通信|通讯|差分|(?:用|要|有|需要)?几根线))", "RS-485", text)
        text = re.sub(r"((?:串行通[讯信]|接口|总线|串口)(?:里|中)?(?:的|是|用的))四八五(?=[。？? ]*$)", r"\1RS-485", text)
    text = re.sub(r"插(?:不)?分传[输数]", "差分传输", text)
    text = re.sub(r"([半全]双)[攻功公]", r"\1工", text)
    text = re.sub(r"[刑行随]机[噪造]声", "随机噪声", text)
    text = re.sub(r"现场可编[成程][名门][阵侦证]列", "现场可编程门阵列", text)
    if re.search(r"误差|精度|定点化|浮点|量化|偏差|时序", text):
        text = re.sub(r"((?:怎么|如何|怎样|需要|进行)(?:去|来)?)[辩辨变编]证(?!法|思维|地|看待|分析)", r"\1验证", text)
    text = re.sub(r"热成[相象]", "热成像", text)
    text = re.sub(r"(温度|电压|电流|读数|信号)直至(?=没变|不变|没有变)", r"\1一直", text)
    text = re.sub(r"(?<=信号)插分|插分(?=信号|线对|走线)", "差分", text)
    if re.search(r"接口|引脚|线序|几根线|连接器", text):
        text = text.replace("硬件人间", "硬件引脚")
    if re.search(r"射频|红外|无线|微波|光学|传感器|探测器|图像|成像|温度|温漂|标定|测温", text):
        text = re.sub(r"传[赶感]气|传赶器", "传感器", text)
        text = re.sub(r"探测气(?=的|漂移|温度|响应|输出|性能|噪声|参数)", "探测器", text)
        text = re.sub(r"温飘", "温漂", text)
        text = re.sub(r"非均[云匀]性[较教]正", "非均匀性校正", text)
        text = re.sub(r"非[致制]冷(?=红外|探测器|焦平面)", "非制冷", text)
        text = re.sub(r"焦平[棉绵](?=阵列|探测器)", "焦平面", text)
    # DDR 的连读、拆读与误听；只改变技术术语本身。
    text = re.sub(r"弟弟\s*R(?![A-Za-z0-9])", "DDR", text, flags=re.I)
    text = re.sub(r"(?<![A-Za-z0-9])V\s*D\s*R(?![A-Za-z0-9])", "DDR", text, flags=re.I)
    text = re.sub(r"(?<![A-Za-z0-9])D\s*D\s*[啊阿](?![A-Za-z0-9])", "DDR", text, flags=re.I)
    text = re.sub(r"(?<![A-Za-z0-9])P\s*R\s*L(?![A-Za-z0-9])", "PLL", text, flags=re.I)
    text = re.sub(r"(?<![A-Za-z0-9])P\s*L\s*L(?![A-Za-z0-9])", "PLL", text, flags=re.I)
    text = re.sub(r"(?<![A-Za-z0-9])P\s*R\s*老师\s*(?:二十五|25)\s*到", "PLL 25MHz", text, flags=re.I)
    text = re.sub(r"((?:系统|核心|主|输入|输出|出入|外部|内部|采样|工作|用户)?)时终"
                  r"(?=频率|周期|域|树|信号|分频|倍频|用了多少|跑多少|是多少|还出入)", r"\1时钟", text)
    text = re.sub(r"手电抹电|手电模电|数电抹电|数电磨电", "数电模电", text)
    text = re.sub(r"没有(?=数电模电)", "没有学过", text)
    text = re.sub(r"签入式", "嵌入式", text)
    text = re.sub(r"限限速度", "传输速度", text)
    if re.search(r"带宽|搬运|通道|传输|数据量", text):
        text = re.sub(r"地调", "DMA", text)
    if fpga:
        for pattern, replacement in _FPGA_PATTERNS:
            text = pattern.sub(replacement, text)
    # 厂商简称不证明系列、位宽或具体型号。只归并实际听到的字母和数字。
    text = re.sub(r"(?<![A-Za-z0-9])S\s*T\s*M\s*(?:3\s*2|三十二|三二)", "STM32", text, flags=re.I)
    text = re.sub(r"(?<![A-Za-z0-9])S\s*T\s*M(?=\s*的?\s*型号)", "STM", text, flags=re.I)
    text = re.sub(r"(?i)(STM32)\s*F\s*(?:一零三|1\s*0\s*3)", r"\1F103", text)
    text = re.sub(r"(?i)(?<![a-z])D\s*H\s*T\s*(?:二十二|二二|2\s*2)(?!\d)", "DHT22", text)
    text = re.sub(r"(?i)(?<![a-z])W\s*2\s*5\s*Q\s*6\s*4(?!\d)", "W25Q64", text)
    text = re.sub(r"(?i)(?<![a-z])Free\s*R\s*T\s*O\s*S(?![a-z])", "FreeRTOS", text)
    return text


# 口语/方言虚词归一，不涉及任何个人资料或技术结论。
_SPOKEN_FORMS = (
    # 孤立的确认音只作应答，保留正文里无法唯一确定的词义和原始转写。
    (re.compile(r"^(?:嗯|哦)?啱(?:么|吗|嘛|吧)[。？?]*$"), "对吗？"),
    (re.compile(r"呢个"), "那个"), (re.compile(r"呢位"), "那位"),
    (re.compile(r"咁样"), "这样"), (re.compile(r"咩事"), "什么事"),
    (re.compile(r"冇错"), "没错"), (re.compile(r"一啲"), "一些"),
    (re.compile(r"仲有"), "还有"), (re.compile(r"嘅"), "的"),
    (re.compile(r"啲"), "的"), (re.compile(r"俾"), "给"),
    (re.compile(r"睇下"), "看一下"), (re.compile(r"睇一?睇"), "看一下"),
    (re.compile(r"佢哋|佢们"), "他们"), (re.compile(r"佢"), "他"), (re.compile(r"乜嘢"), "什么"),
    (re.compile(r"系咪"), "是不是"), (re.compile(r"点解"), "为什么"),
    (re.compile(r"签入式"), "嵌入式"),
)


def _hotword_outputs(hotwords: str) -> list[str]:
    outputs = []
    for part in re.split(r"[，,、;\n；]", (hotwords or "")[:4096]):
        src, sep, dest = part.strip().partition("=")
        value = dest.strip() if sep else src.strip()
        src = src.strip()
        if 1 <= len(src) <= 50 and 1 <= len(value) <= 50 and value not in outputs:
            outputs.append(value)
    return sorted(outputs, key=len, reverse=True)


def _hotword_pattern(term: str):
    expr = re.escape(term)
    if term and term[0].isascii() and term[0].isalnum():
        expr = r"(?<![A-Za-z0-9])" + expr
    if term and term[-1].isascii() and term[-1].isalnum():
        expr += r"(?![A-Za-z0-9])"
    return re.compile(expr, re.I)


def repair_domain_text(text: str, domain: str = "", hotwords: str = "") -> str:
    """修正能在上下文中确定的术语误听，保持普通词、未知专名和原句结构。

    同一函数在 ASR 后、判题前和旧转写重新生成时幂等执行；domain 可传岗位名。
    """
    if not text:
        return text
    protected = []
    terms = _hotword_outputs(hotwords)
    if terms:
        def hide(match):
            index = len(protected)
            protected.append(match.group(0))
            return f"\ue100{index}\ue101"
        for term in terms:
            text = _hotword_pattern(term).sub(hide, text)
    text = re.sub(r"(?<=毕业论文或者)毕社", "毕设", text)
    text = re.sub(r"标要性(?=.{0,12}比对)", "必要性", text)
    text = re.sub(r"用电符合(?=的数据)|(?<=有)用电符合", "用电负荷", text)
    text = re.sub(r"(光伏的?)(?:处力|处理)(?=数据)", r"\1出力", text)
    text = text.replace("电力信务市场", "电力现货市场")
    text = re.sub(r"一页只(?=.{0,8}比 *P *T)", "一页纸", text)
    text = re.sub(r"(一页纸.{0,8}比 *)P *T(?= *更难)", r"\1PPT", text)
    text = re.sub(r"\bC +S +V\b", "CSV", text, flags=re.I)
    original = text
    if re.search(r"接收|传输|握手|收发", text) and not re.search("证书|证件|机构|许可", text):
        text = re.sub("发证(?=方|端|的一方)", "发送", text)
    if re.search(r"单片机|采样|显示屏|传感器|温度|液晶",text):
        text = re.sub(r"(?<=单片机)祥目", "项目", text)
        text = re.sub(r"叶清[蜓屏]|液晶[平瓶]", "液晶屏", text)
        text = re.sub(r"彩样(?=率|值|数据|任务|拖|停|频率)", "采样", text)
        text = re.sub(r"(探头|传感器)八了", r"\1拔了", text)
        text = text.replace("挟驶","显示")
    if re.search("调出|回看|历史|记录|绘制|画图", text):
        text = text.replace("去线", "曲线")
    if re.search(r"门阵列|可编[程成]逻辑|FPGA|单片机|嵌入式", text+" "+domain, re.I):
        text = re.sub(r"[客可]编[者成程](?=门阵列|逻辑)", "可编程", text)
        text = text.replace("运算单运", "运算单元")
        text = re.sub(r"(?<=回到)闭社|(?<=说回)闭社", "毕设", text)
        if re.search(r"采集|单片机|门限|阈值|配置|保[健警]门", text):
            text = text.replace("保健门线", "报警门限")
            if re.search(r"回复|应答|存储|掉电|电源|关机",text) and not re.search("调试|程序|打断点|断点续传",text):
                text = text.replace("断点", "断电")
        if re.search(r"存储芯片|闪存|反复写|重复写|擦写",text):
            text = re.sub(r"(?<=会)差(?=[一二三四五六七八九十\d]+[遍次])|(?<=一直)查(?=[吗呢？?])", "擦", text)
        if re.search(r"屏幕|采集|采样",text) and "读数" in text:
            text = text.replace("踩下来", "采下来")
        if re.search(r"下班|白班|夜班",text) and "记录" in text:
            text = text.replace("百天", "白天")
    # 单独的缩写和同音词可能另有含义。用同一话轮的协议名、传输动作约束纠音。
    if re.search(r"串口|串行|UART|总线|通讯|通信|SPI|波特|传输", text, re.I):
        text = re.sub(r"波[客特][率利]", "波特率", text)
        text = re.sub(r"(?<![A-Z])C\s+R\s+C(?=\s*校验)", "CRC", text, flags=re.I)
        text = re.sub(r"(?<![A-Z])U\s+R\s*的?口", "UART 口", text, flags=re.I)
        text = re.sub(r"(?<![a-z])I\s*(?:[²2]|二|方|I)\s*C(?![a-z])", "I2C", text, flags=re.I)
        if re.search(r"UART|SPI|总线", text, re.I):
            text = re.sub(r"(?<![A-Z])I\s*P\s*O\s*C(?![A-Z])", "I2C", text, flags=re.I)
        if "波特率" in text:
            text = text.replace("传说", "传输").replace("近置", "进制")
    if re.search(r"单片机|嵌入式|可编程逻辑", text):
        text = re.sub(r"(?<![A-Z])F\s+P\s+G(?!\s*[A-Z])", "FPGA", text, flags=re.I)
        if "岗位" in text:
            text = text.replace("构件", "固件").replace("投径", "投递")
    if re.search(r"图像|像素|锐化|边缘|算法", text+" "+domain):
        text = text.replace("边缘能廓", "边缘轮廓").replace("局育分割", "区域分割")
    text = re.sub(r"项目经理(?=.{0,8}(?:在校|在学校).{0,8}(?:进行|完成))", "项目经历", text)
    if re.search(r"野火|开发板|F103|STM32|嵌入式|单片机", text+" "+domain, re.I):
        text = re.sub(r"(?:巴豆|霸道|八道|巴道)\s*(?:V\s*[二2]|维二)(?!\d)", "霸道V2", text, flags=re.I)
    if re.search(r"Verilog|FPGA|HDL|赋值", text+" "+domain, re.I):
        text = re.sub(r"堵塞(?=.{0,5}非阻塞|赋值)", "阻塞", text)
        # 先于方言字替换，仅在 HDL 的语言能力询问中恢复名称。
        text = re.sub(r"(?<=会)[俾比维](?:[老洛]个?|\s*log)(?=吗|么|编程)", " Verilog ", text, flags=re.I)
        text = re.sub(r"(?<![A-Za-z])(?:system|st)\s+vir?\s*log(?![A-Za-z])", "SystemVerilog", text, flags=re.I)
        text = re.sub(r"方\s*(?:nc|c)?tion(?=\s*[和与]\s*task(?![a-z]))", "function", text, flags=re.I)
    if re.search(r"第[一二两三四五六七八九十0-9]+个(?:创目|项目)", text):
        text = re.sub(r"(?<=个)创目|(?<=的)创目", "项目", text)
        text = re.sub(r"(?<=什么样的)创物(?=[。？?]|是|$)", "项目", text)
        if not re.search("颜色|外观|色彩|棕色|外壳|材质", text):
            text = re.sub(r"(?<=什么样的项目)是褐色吗", "是课设吗", text)
    text = re.sub(r"英语四二级", "英语四六级", text)
    text = re.sub(r"(都?包[含括](?:了)?)(?:在些|那些)(?=[。？?！!\s]*$)", r"\1哪些", text)
    hardware = _has_hardware_context(text, domain) or bool(re.search(r"(?i)S\s*T\s*M\s*(?:3|三)|D\s*H\s*T\s*2|Free\s*R\s*T\s*O\s*S|W\s*25\s*Q", text))
    fpga = _has_fpga_context(text, domain)
    if hardware:
        text = _repair_hardware(text, fpga)
    elif fpga:
        for pattern, replacement in _FPGA_PATTERNS:
            text = pattern.sub(replacement, text)
        text = _repair_hardware(text, True)
    for pattern, replacement in _SPOKEN_FORMS:
        text = pattern.sub(replacement, text)
    # 一般口语误听，不依赖岗位。
    text = re.sub(r"你这个?别设计", "你这个毕业设计", text)
    text = re.sub(r"你的别设计", "你的毕业设计", text)
    text = re.sub(r"(介绍|说说|讲讲|讲一下)(?:一下)?(?:这个|那个)?别设计", r"\1毕业设计", text)
    text = re.sub(r"(?<![A-Za-z])(?:AFFER|OFER)(?![A-Za-z])", "offer", text, flags=re.I)
    text = re.sub(r"(?<![A-Za-z])A +I(?![A-Za-z])", "AI", text)
    text = re.sub(r"(?<=你的)(?:必舍|闭舍)|[毕必]舍(?=项目|设计)", "毕设", text)
    text = re.sub(r"(?<=你的)课舍|课舍(?=项目|设计)", "课设", text)
    text = re.sub(r"最大成[额诺](?=是|有|[啊呀呢。？?])", "最大成果", text)
    text = re.sub(r"你是什么写的", "你用什么写的", text)
    text = re.sub(r"是什么软件开发的", "用什么软件开发的", text)
    text = re.sub(r"[ \t]{2,}", " ", text)
    for index, value in enumerate(protected):
        text = text.replace(f"\ue100{index}\ue101", value)
    return text if text != original else original


# 不需要模型回答的社交/收尾/口头确认。返回稳定的原因码，便于测试和界面提示。
_SOCIAL_FULL = re.compile(
    r"^(?:那个|就是|嗯+|呃+|啊+|哦+|哎+|诶+|唉+|喂+)?[，,。.！!？?\s]*"
    r"(?:(?:你|您|大家)?好(?:呀|啊|哇)?|哈喽|hello|hi|喂+|在吗|在不在|"
    r"(?:你|您)?听得到吗|(?:你|您)?听得见吗|(?:你|您)?能听[得见]到吗|(?:你|您)?可以听到吗|"
    r"(?:你|您)?能听到吗|(?:你|您)?能听见吗|(?:你|您)?听得清吗|"
    r"你好.*听[得见]?到吗|(?:你|您)好(?:我是|这边是)?|"
    r"OK|okay|好的?|好吧|行吧?|可以|嗯+|哦+|噢+|喔+|啊+|呃+|诶+|哎+|唉+|"
    r"谢谢(?:你|您)?|感谢|辛苦了|再见|拜拜|回头见|下次见|"
    r"了解(?:了)?|明白(?:了)?|清楚(?:了)?|知道了|收到|没问题)"
    r"(?:[，,。.！!？?\s]*(?:好的?|行|嗯+|哦+|谢谢|知道了|明白|可以))*[。.！!？?\s]*$",
    re.I,
)
_CLOSING = re.compile(
    r"(?:今天|本次|这场|这个|我们的)?(?:技术面|面试|沟通|交流|初面|一面|二面).{0,10}"
    r"(?:就到这|到这里|结束了|先这样|就结束|差不多结束|到此为止)|"
    r"(?:后续|后面|之后|结果).{0,18}(?:通知|联系|沟通|反馈|人事|HR)|"
    r"(?:今天|那今天).{0,8}(?:先这样|就这样|到这)|拜拜|再见|回头见|下次见|"
    r"今天就结束了|行[，,]?那(?:我们)?(?:今天)?就(?:这样|结束)",
    re.I,
)
_CLOSING_START = re.compile(
    r"^(?:好的?|好|嗯+|呃+|啊+|哦+|OK|okay|行|那|那么|今天|本次|这场|我们|咱们|就|先|感谢|谢谢|辛苦|再见|拜拜|[\s，,。.！!])+",
    re.I,
)
_CLOSING_QUESTION = re.compile(r"[？?]|吗|么|呢|如何|怎么|怎样|多久|什么时候|哪些|什么|为什么|为何|能否|是否|可否|能不能")
# 短追问若只是要求确认记忆/态度，没有技术主题，交给它单独自动回答只会产生套话。
_BACKCHANNEL = re.compile(
    r"^(?:那|嗯|哦)?[，, ]*(?:记得吗|还记得吗|知道吧|知道吗|明白吗|明白了?吗|懂吗|听懂了吗|"
    r"理解吗|清楚了吗|对吧|是吧|是不是|对不对|可以吧|行吧|好吗|记住了吗)[。.！!？?\s]*$",
    re.I,
)
_CONFIRM_TAIL = re.compile(r"(?:是不是|是吧|是吗|是嘛|对吧|对吗|明白吗|懂吗|理解吗|记住了吗|可以吧|行吧)[。.！!？?\s]*$")


def social_non_question(text: str) -> str:
    """寒暄、应答、收尾或纯确认语返回原因，正常问题/技术主题返回空串。"""
    value = (text or "").strip()
    if not value:
        return "empty"
    compact = re.sub(r"\s+", "", value)
    if (len(value) <= 90 and _CLOSING.search(value) and _CLOSING_START.match(value)
            and not _CLOSING_QUESTION.search(value)):
        return "closing"
    if _BACKCHANNEL.fullmatch(compact):
        return "backchannel"
    if _SOCIAL_FULL.fullmatch(value):
        return "social"
    return ""


def confirmation_only(text: str) -> bool:
    """末尾只求认同的短句；带明确技术对象/问法时不视为纯确认。"""
    value = (text or "").strip()
    if not _CONFIRM_TAIL.search(value):
        return False
    # 明确改变检查范围或提出充分性条件的追问，不属于单纯求认同。
    if re.search(r"(?:只|仅|光)(?:看|查|读|验|检查|测|用|靠|保留).{2,26}(?:能|够|可以|是否|都|保证)",value):
        return False
    # 带疑问词或具体技术属性的仍是技术是非题。
    if re.search(r"什么|怎么|如何|为什么|为何|哪些|哪个|区别|原理|多少|几[个层种]|能否|是否", value):
        return False
    return len(re.sub(r"\s+", "", value)) <= 24


# 需要本人表态/经历确认的软性问题。本地小模型自动回答容易变成通用职业建议，自动模式暂缓。
_SOFT_PERSONAL = re.compile(
    r"考研|读研|保研|二战|三战|升学|深造|留学|"
    r"职业规划|未来(?:的)?规划|三到五年|五年规划|长期打算|发展方向|"
    r"(?:为什么|为啥)(?:应聘|投递|加入|想进)|(?:为什么|为啥)(?:选择|选|来).{0,8}(?:公司|岗位|行业|职业)|"
    r"求职动机|应聘动机|求职意向|意向城市|工作地点|期望地点|想去哪里|想去哪|"
    r"工作.{0,4}(?:哪里|哪座城市|地点|地方)|去哪里工作|在哪(?:里|儿)?工作|"
    r"(?:你的|您的|我的|期望(?:的)?|要求(?:的)?|理想(?:的)?|税前|税后|当前|目前)?(?:薪资|薪酬|工资|待遇)"
    r"(?:范围|要求|期望|多少|水平|结构|怎么谈|能接受|可以接受|满意|面议)|"
    r"(?:期望|要求|希望|能接受|可接受|怎么谈|谈谈).{0,6}(?:薪资|薪酬|工资|待遇)|"
    r"到岗|入职时间|多久(?:可以|能)?到岗|"
    r"加班|工作强度|强度能|接受.{0,4}(?:加班|出差|强度|压力)|能接受吗|能接受吗|抗压|"
    r"(?:你的|您的|你个人|个人|自己)(?:的)?(?:优缺点|优势(?:和|与)?不足|优点|缺点|最大(?:的)?优势|最大(?:的)?缺点)|"
    r"你(?:最大(?:的)?|最)(?:优点|缺点|优势|不足|短板)|"
    r"自我评价|性格怎么样|最大的优势是什么|最大的缺点是什么|"
    r"兴趣爱好|爱好是什么|家庭情况|有(?:没有)?(?:对象|女朋友|男朋友|结婚)|父母|亲友|"
    r"(?:拿到|收到|手上|几个|两[个份]|其他|这[个份]).{0,5}offer|offer.{0,8}(?:公司|待遇|接受|选择)|录用.{0,8}选择|更愿意去|"
    r"(?:比赛|竞赛|大赛).{0,16}(?:主要)?(?:做|干|内容|流程|负责|经历|怎么准备)|"
    r"还有(?:什么|其他)问题.{0,8}(?:想问|要问|咨询)|你有什么想问|有没有(?:什么)?想(?:问|咨询|了解)?|"
    r"(?:想做|想在|想从事|希望从事|愿意做|想进入|想进).{0,12}领域|为什么.*领域",
    re.I,
)
# 明确的“刚才/这个/这种/有一个…”等指代，自动回答需已有可信锚点或足够技术实体。
_UNRESOLVED = re.compile(
    r"^(?:那|嗯|呃|啊|那个|这个|就是)*(?:它|它这|他|她|其中|有一个|这个|那个|这种|那种|这一块|这块|这方面|这一点|这一点上|"
    r"加的什么|或者是最基础|或者最基础|最基础的是|是否含|有什么预期|有一个预期|预期吗|强度能接受吗)"
)


def soft_personal(text: str) -> bool:
    value = text or ""
    if (re.search(r"(?:薪资|薪酬|工资|待遇|加班|考勤)(?:管理|统计|计算|核算).{0,8}(?:系统|平台|软件|表|数据库|模块)", value)
            and not re.search(r"你的|期望|要求|能接受|接受吗|怎么谈", value)):
        return False
    return bool(_SOFT_PERSONAL.search(value))


def unresolved_fragment(text: str, has_technical_entity: bool, anchored: bool) -> bool:
    value = (text or "").strip()
    if not value:
        return True
    if confirmation_only(value):
        return True
    if re.search(r"加的什么|或者是最基础|是否含|首课呢|工作好就|呢首|[嘅啲乜佢咁]|什么软件开发的|^也是[^？?]{0,8}的[。.]", value):
        return True
    if _UNRESOLVED.search(value) and not has_technical_entity and not anchored:
        return True
    return False


# 通用“纯口癖/含糊到无法恢复”的短片段。不是按长度一刀切：短而完整的问题如“DMA 呢？”保留。
_GIBBERISH = re.compile(
    r"^(?:[哦噢喔啊呃嗯诶哎唉喂咁嘛吗呀吧哈嘿哇咯嘞啦]|[OK]{1,3})+[。.！!？?\s]*$",
    re.I,
)


def interjection_only(text: str) -> bool:
    return bool(_GIBBERISH.fullmatch((text or "").strip()))


def dialect_review(text):
    """仅作界面提示，原始普通话转写和历史资料均保留。"""
    return bool(re.search(r"[嘅啲乜佢咁俾睇喺哋咩冇嗰咗唔啱嘢]", text))
