"""面试练习中的工程参考。题面决定协议、数据量和任务，材料不能证明做过某项工作。"""
import re

from .reference import technical_notes
from .voice_draft import Draft

_BUS = re.compile(r"(?<![A-Z])(?:UART|I[2²I]C|SPI)(?![A-Z])", re.I)
_CRC = re.compile(r"C\s*R\s*C", re.I)
_RESET = re.compile("换个|换到|回到|不谈|另一个|接下来|新问题|先不|岗位|实习|薪资|课程|考研")
_IMAGE = re.compile(r"图像|图片|像素|灰度|轮廓|锐化|对比度|边缘|影像|画面")
_CLAIM = re.compile(r"当时|亲自|你.{0,10}(?:用[了过的]|负责|做过|学过|实现过)|项目中|你的项目|做过一些学习")
_CV_REF = ("OpenCV · Histogram Equalization / Image Filtering\n"
           "https://docs.opencv.org/4.x/d5/daf/tutorial_py_histogram_equalization.html\n"
           "https://docs.opencv.org/4.x/d4/d86/group__imgproc__filter.html")


def _duration(q):
    # 示例的起止位和速率必须显式写出。题设给了其他帧格式时不偷换条件。
    match = re.search(r"(?<![\d.])(\d{1,6}(?:\.\d+)?|两+|二|一|三|四|五|八)\s*(MiB|MB|兆|KB|KiB|字节)", q)
    if not match or re.search(r"(?:\d[EON]\d|校验位|停止位|数据位|兆比特|比特率|Mbps|Kbps|兆波特|波特率为零|千波特)", q, re.I):
        return "按有效字节数乘每帧位数，再除以波特率，就能先估出线上的最短时间。"
    n, unit = match.groups()
    count = float(n) if n[0].isdigit() else (2 if n.startswith("两") else "零一二三四五六七八".index(n))
    scale = {"兆":10**6, "MB":10**6, "MiB":2**20, "KB":1000, "KiB":1024, "字节":1}[unit]
    rates = re.findall(r"(?<!\d)(\d{4,8})(?!\d)(?!\s*(?:[KM]|字节|兆))", q)
    if len(rates)>1 or re.search(r"\d\s*[kM](?:bps|波特)|\d\s*万", q, re.I):
        return "按 8N1 估算，每字节占十个位时间，净字节率最多是波特率的十分之一。"
    baud = int(rates[0]) if rates else 115200
    if baud <= 0:
        return "波特率必须大于零才能估算传输耗时。"
    seconds = count*scale*10/baud
    return (f"按 {count:g} {'MB' if unit=='兆' else unit}、{baud} 波特、8N1 估算，每字节在线上占十位，"
            f"连续发完至少约 {seconds:.3g} 秒。")


def _note(text, source):
    return Draft("技术推演 · 题面条件", text, source, material=text)


def engineering_draft(session, index, question):
    q = question
    if _CLAIM.search(q):
        return
    previous = []
    for t in reversed(session.turns[max(0,index-4):index]):
        if _RESET.search(t["q"]):
            break
        previous.append(t["q"])
    prev = previous[0] if previous else ""
    if re.search(r"去噪|锐化|对比度|轮廓|分割|噪声", q) and _IMAGE.search(q+prev):
        steps = []
        if re.search("分割", q):
            steps.append("目标与背景灰度差大时先试阈值分割，用标注区域的交并比检查效果。")
        if re.search("对比度|灰度|增强", q):
            steps.append("先看直方图，整体偏灰可以做分位拉伸，局部明暗差异大可以分块做限幅均衡，限制暗部噪声的放大。")
        if re.search("锐化|边缘|轮廓|去噪|噪声", q):
            steps.append("我会先用双边滤波保边降噪，再把平滑后的图减去低通结果，给明显边缘少量加回高频分量。平坦区不加，避免把噪声一起放大。最后对比平坦区标准差和边缘过冲。")
        if steps:
            return _note("".join(steps), _CV_REF)
    if "串口" in q and re.search(r"图[像片]|文件|字节|数据包", q) and re.search(r"速|时间|多久|带宽|快", q):
        return _note(_duration(q)+"先测空闲间隙。空隙大就用 DMA 双缓冲连续送数，已经满载就要提高两端支持的波特率、压缩数据或换高速接口。DMA 本身不会提高线速。",
                     technical_notes("UART DMA")[1])
    if (_CRC.search(q) and re.search("用|需要|是否|怎么|如何|步骤|流程|做法|做|原理",q)) or (_CRC.search(prev) and re.fullmatch(r"(?:还有|那|没有|没有别的|相关的|其他的|吗|呢|什么|有|[。？? ])+",q)):
        if not _CRC.search(q):
            body = "还可以检查帧长度和序号，用超时和重传处理丢帧。奇偶校验只能发现部分位错，不能替代整帧校验。"
        else:
            body = ("要看上层协议是否要求。先统一覆盖字节、多项式、初值、反射方式和结果异或值，按约定顺序更新余数，"
                    "把校验值按协议字节序附到帧尾。接收端按同样约定复算并比较，用已知测试帧核对两端。总线的 ACK 不能替代整帧检错。")
        return _note(body, "通信工程练习 · 帧检错与接收检查")
    # 前面列出的技能与实际被点名的接口分开。
    focus = re.split(r"关于|先讲|只说|只讲|就说|挑出|重点讲|先说|只问", q)[-1]
    buses = list(dict.fromkeys(t.upper().replace("IIC","I2C").replace("I²C","I2C") for t in _BUS.findall(focus)))
    if len(buses)>=2 and re.search("原理|描述|说说|介绍|区别|对比|差别|讲讲",q):
        desc,refs=technical_notes(" ".join(buses))
        return _note(desc, refs)
    if ("波特率" in q and not re.search("CAN|以太网|调制|RS-?485|乱码|误差|偏差|容差|错配|不一致|不匹配|不一样|错帧|接收错误|两(?:端|边).{0,8}不同", q, re.I)
            and (re.search("串口|UART|异步",q+prev,re.I) or "UART" in buses)):
        parts = []
        if re.search("进制|指令|命令|编码|格式",q):
            parts.append("指令字节由设备的上层协议规定。发十六进制 0x41 是一个字节，发字符串“41”是两个 ASCII 字节。")
        if re.search("多少|常用|常见|哪些|设置", q):
            parts.append("常见设置有 9600、19200、57600 和 115200，两端要约好波特率、数据位、校验和停止位。")
        if re.search("影响|不同|高低|提高|关系|速度|更快",q) or not parts:
            parts.append("同样按 8N1，波特率翻倍，理想传输时间减半。位周期更短，线缆和电平转换的带宽、时钟误差都要核实，可以逐档测试误码和丢帧。")
        return _note("".join(parts),technical_notes("UART")[1])
    uncertain = (not buses and re.search(r"F\s*O\s*C\s*通[信讯]",q,re.I)
                 and not re.search("电机|驱动|矢量|电流",q) and any("I2C" in t for t in previous))
    if buses==["I2C"] or uncertain:
        if not re.search("从机地址|设备地址|地址位|位寻址|地址长度|地址宽度",q) and re.search("位|比特|字节",q) and re.search(r"传|发|收|读|写|适配",q):
            size = re.search(r"(?<![\d.])(\d+|十六|二十四|三十二|六十四|八)\s*(?:比特|位)",q)
            count = {"十六":16,"二十四":24,"三十二":32,"六十四":64,"八":8}.get(size[1], size[1]) if size else None
            prefix = "您说的接口是前面的 I2C 吗？如果是，" if uncertain else ""
            packing = (f"{count} 位有效数据拆成 {int(count)//8} 个字节，" if count and int(count)>0 and int(count)%8==0 else "先按器件手册把数据排进字节，")
            return _note(prefix+packing+"总线仍按每 8 位跟一个应答位传输。高低字节先后和能否连读看器件手册。主机连读时前面的字节回 ACK，最后一个回 NACK 再停止。",technical_notes("I2C")[1])
        if re.search("规[则范]|原理|时序|怎么用|流程|怎么通|步骤|如何去做",q):
            return _note(technical_notes("I2C")[0]+"以常见寄存器读取为例，先写寄存器地址，再重复起始切到读，最后一个字节由主机回 NACK 后停止。",technical_notes("I2C")[1])


def role_context(library, session, i, q):
    """代词回指只读当前题之前的面试官话段，匹配本公司、本岗位已确认说明。"""
    if (session.resume and hasattr(library,"_resume_row") and re.search("本科|在校|专业",q)
            and re.search(r"学习.{0,15}(?:偏向|侧重|为主)|学了哪些课|主要课程",q)):
        row = library._resume_row(session.resume)
        if row and isinstance(row[1],str):
            subjects = re.search(r"(?:相关|核心|主修|主要)课程[：: \t　]+([^。；\n]{3,110})",row[1])
            if subjects:
                text = "我本科的相关课程有"+subjects[1]+"。"
                chips = [c for c in ("FPGA","STM32") if c in row[1] and (c in q or (c=="STM32" and "单片机" in q))]
                if chips:
                    text += "项目里还涉及"+" 和 ".join(chips)+"，这部分可以结合工程具体展开。"
                return Draft("已确认简历 · 课程与工程",text,"【本人已确认 · "+row[0]+" / 教育经历】\n"+subjects[0],material=text)
    if not session.company or not session.job or not hasattr(library, "role_materials"):
        return
    interest = re.search(r"(?:岗位|工作|方向|职位).{0,8}(?:兴趣程度|感兴趣|兴趣如何)",q)
    understanding = re.search(r"对.{0,6}(?:它|他|这方面|该岗位|我们).{0,6}(?:理解|认识|了解)",q)
    if not (interest or understanding):
        return
    rows = library.role_materials(session.company, session.job)
    if not isinstance(rows, list):
        return
    from .answer_support import _matched
    prior = ""
    indices = session.turns[i].get("transcript_rows") or []
    if indices:
        prior = " ".join(t.get("text","") for t in session.transcript[max(0,min(indices)-6):min(indices)]
                         if t.get("who")=="system")
    if not interest and not re.search(r"我们.{0,16}(?:做|公司|业务|产品|岗位|负责)|岗位|职位|贵司",prior+q):
        return
    hits = _matched(rows, "岗位理解" if interest else "公司业务")
    if not hits:
        return
    _, name, body = hits[0]
    material = body.partition("依据：")[0].strip()
    if not material:
        return
    if interest:
        text = "如果符合你的意愿，可以这样说。我比较感兴趣的是，"+material.split("。")[0].removeprefix("岗位目标是")+"。"
        if "。" in material and len(material.split("。"))>2:
            text += material.split("。")[1]+"。"
    else:
        text = "我的理解是，"+material.split("。")[0]+"。"
        if len(material.split("。"))>2:
            text += material.split("。")[1]+"。"
    return Draft("岗位练习 · 需核对意愿" if interest else "岗位练习 · 业务理解",
                 text, f"【{name}】\n{body[:1000]}", material=material[:700])
