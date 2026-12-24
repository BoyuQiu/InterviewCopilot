"""内置技术资料，仅作工程参考，不能充当个人经历。"""
import re
from decimal import Decimal

_MICROCHIP = "https://onlinedocs.microchip.com/oxy/"
_NOTES = {
    "RS-485": (
        "RS-485 定义差分物理层。常见半双工总线用 A、B 两根信号线共享收发，另按设计处理参考地与隔离。"
        "全双工常用两对共四根信号线。接收器判断线间电压差，对两线共同叠加的干扰有抑制作用。"
        "以常用半双工收发器为例，总线侧 A/B，逻辑侧 DI 是驱动器数据输入，接 UART TX。"
        "RO 是接收器数据输出，接 UART RX。DE 高电平开启发送，/RE 低电平开启接收。"
        "引脚命名和极性查具体手册。Modbus RTU 是上层帧协议，不能反推实际接线。",
        "https://www.ti.com/lit/an/slla272d/slla272d.pdf",
    ),
    "UART": (
        "UART 是通用异步收发器。异步通信不需要收发双方共享时钟线。"
        "常用 TX 和 RX 传输数据，双方约定波特率和帧格式，用起始位、数据位、可选校验位及停止位组成一帧。",
        "https://developerhelp.microchip.com/xwiki/bin/view/products/mcu-mpu/32bit-mcu/ap-exercises/lab7/step1/",
    ),
    "I2C": (
        "I2C 通过 SCL 时钟线和 SDA 数据线通信，常规模式用开漏加上拉。"
        "主机发起始条件，常用七位地址加一位读写方向，接收方在每个字节后的第九拍应答。",
        "https://www.nxp.com/docs/en/user-guide/UM10204.pdf",
    ),
    "SPI": (
        "SPI 是同步串行接口，通常由主机提供 SCK 时钟。经典四线模式用 MOSI 和 MISO 双向传输，可全双工，"
        "主机通常通过片选信号选择设备。",
        _MICROCHIP+"GUID-EF58F3A9-B49B-4C31-A7EC-B71EBB831870-en-US-5/GUID-4C274674-5A7F-4440-BA70-C2A4B5003996.html",
    ),
    "DMA": (
        "DMA 指直接内存访问。配置后，控制器可在外设寄存器与内存或不同内存区域之间搬运数据，"
        "无需 CPU 逐项读写。具体传输方向和触发条件依芯片而定。",
        _MICROCHIP+"GUID-51DDFE08-15B0-47B7-B507-52F360800F5A-en-US-3/GUID-B637B234-6FF8-422B-AD97-FA7167C1D67B.html",
    ),
}


# 主题资料只说明约束与适用条件，不存放题目原文、说话人或特定项目。
# 先用本轮和上文确定主题，再按本轮的概念匹配小节。只有相关的段落进入模型。
STREAM_TOPIC = re.compile(r"串口|异步串行|UART|字节流|数据帧|帧头|包尾|帧尾|收发缓冲", re.I)
STREAM_DETAIL = re.compile(r"半包|半帧|残帧|分帧|拆帧|拆包|粘包|转义|定界|重同步")
PLL_MATH = re.compile(r"公式|计算|怎么算|如何算|怎么求|如何求|推导|倍频|分频|频率关系|频率.{0,10}关系|表达式")

_TOPICS = (
    (r"PLL|锁相环", PLL_MATH,
     "PLL 频率合成", "https://docs.amd.com/v/u/en-US/ug472_7Series_Clocking", (
         (r".", "以带输入分频 D、反馈倍频 M 和输出分频 O 的 PLL 为例，锁定时 fVCO = fin × M / D，"
                "fout = fin × M / (D × O)。先检查参考时钟和 VCO 频率范围，再核对各级分频限制。实际配置以器件手册和工程时钟树为准。"),
     )),
    (r"任务通知|xTaskNotify", r"队列",
     "FreeRTOS 任务通知与队列", "https://www.freertos.org/Documentation/02-Kernel/02-Kernel-features/03-Direct-to-task-notifications/05-As-mailbox", (
         (r".", "在 FreeRTOS 中，任务通知直接发给指定任务，每个通知槽有状态和一个 32 位值，适合唤醒、计数或传递事件位。"
                "队列可按配置的深度保存多条定长消息，按项复制，允许多个任务等待接收。要保留每条独立消息时优先用队列。"),
     )),
    (r"环形|循环队列|循环缓冲|环状|ring buffer|circular buffer",
     r"指针|数据|队列|溢出|读写|缓冲|入队|出队|生产者|消费者",
     "循环队列", "https://docs.kernel.org/core-api/circular-buffers.html", (
         (r"工作|实现|原理|设计|结构",
          "以环形缓冲区为例，固定数组首尾相接，写端推进写下标，读端推进读下标，到末尾回绕。并发访问要保证数据先于对应下标对另一端可见。"),
         (r"判满|判空|空|满|下标|指针|相等|区分",
          "环形队列可预留一个空槽，读写下标相等为空，写下标加一对容量取模后等于读下标为满，可用容量少一。也可显式维护计数或满标志。"),
         (r"积压|扩大|容量|溢出|覆盖|丢|处理|接收|速度|速率",
          "缓冲只能吸收暂时的突发。若生产速率持续大于消费速率，增加容量只延后溢出，应提高消费吞吐或向上游施加背压。不能限流时要明确丢弃策略并记录丢失。"),
     )),
    (r"缓存|cache|redis|读到旧|查到旧|过期时间",
     r"数据|命中|更新|读|查|过期|失效|一致性|并发|回源",
     "旁路缓存", "https://learn.microsoft.com/azure/architecture/patterns/cache-aside", (
         (r"访问|查询|加速|性能|响应|命中",
          "读多写少的热点数据可使用旁路缓存，先按键查缓存，未命中再查数据库并回填。关注命中率和响应延迟，先排查慢查询和不必要的读。"),
         (r"更新|修改|改过|旧|一致性|过期时间",
          "若采用旁路缓存，可先更新数据库，再失效对应缓存。缩短过期时间能缩短旧值存活窗口，却不能保证强一致，太短还会加大回源负载。要求严格最新值时直接读权威数据源。"),
         (r"并发|雪崩|同时失效|回源",
          "大量键集中失效可能触发回源洪峰，可将过期时间打散、合并同一键的并发加载，配合限流保护数据库。"),
     )),
    (STREAM_TOPIC.pattern,
     STREAM_DETAIL.pattern + r"|分隔|帧头|帧尾|包尾|边界|消息|错位|校验|同步|标记|标志|字节|不完整|分批",
     "字节流分帧", "https://datatracker.ietf.org/doc/html/rfc1662#section-4", (
         (r"拆|分成|几次|分批|缓冲|读取|不完整|半包|半帧|残帧",
          "串口提供字节流。应用每次读到多少由数据到达时机、缓冲区、读请求和超时决定，不保证一次读到一条消息。需缓存未完整的部分。"),
         (r"分开|区分|相邻|粘|两条|多条|分帧|长度|半包|半帧|残帧",
          "可以约定帧头和长度字段。先校验长度是否合法，长度非法时重新找帧头。长度合法但数据还没到齐就缓存起来，留到下次拼接。收到完整帧后按长度取走一帧，再处理剩余数据。"),
         (r"正文|内容|转义|冲突|标志|分隔",
          "仅靠分隔符会误截正文。可规定正文中的分隔符与转义符都转义，接收端只认未转义的分隔符，解帧后还原。"),
         (r"丢|少|缺|错位|乱码|下一|重找|同步|校验",
          "协议恢复同步时先按长度上限、超时或校验淘汰坏帧，再扫描下一个合法起始标志，用长度和校验验证候选帧。没有同步线索的纯长度协议可能无法可靠恢复。"),
     )),
    (r"整数|数组|数列|序列|哈希表|统计词频|众数|元素|列表|一组数",
     r"频次|频率|(?:出现|重复).{0,5}(?:几次|最多|最少|次数)|次数|众数|频数|计数",
     "计数与分组", "https://docs.python.org/3/library/collections.html#collections.Counter.most_common", (
         (r"最多|频次|频率|众数|计数",
          "无序输入可以用哈希表累计频次。每读一个数就把它的计数加一，同时记住频次最高的数。平均时间 O(n)，额外空间 O(k)，k 是不同数字的个数。"),
         (r"并列|同样|相同|相等|一样|平手",
          "并列处理由题意决定，未指定先明确规则。可返回全部，也可规定按第一次出现的顺序或按值破除并列。"),
         (r"排序|有序|排好|额外|空间|开表",
          "已排序数据的同值连续，只需跟踪当前段与最佳段，别漏掉最后一段。求单个众数仅需常量额外空间和线性时间。"),
         (r"为空|空数组|空序列|都没有|也没有|零个|无元素",
          "空序列没有众数，应在遍历前判空，按接口约定明确返回无结果或抛出异常，不能把合法数值当成无结果。"),
     )),
    (r"计数器|共享变量|多线程|两个线程|互斥|加锁|死锁|原子操作|并发",
     r"同时|并发|自增|锁|递增|原子|冲突|共享|竞争",
     "并发访问", "https://docs.oracle.com/javase/tutorial/essential/concurrency/interfere.html", (
         (r"同时改|偏小|减少|自增|竞争|不同步",
          "并发更新共享计数器存在丢失更新风险。读、改、写不是整体原子操作，两个执行流可能读到相同旧值并相互覆盖，应使用原子加法或同一把锁。"),
         (r"volatile|易变|可见性|声明|修饰符",
          "单靠 volatile 不保证复合读改写的原子性。Java 的可见性保证也不能代替原子增量。C/C++ 中应改用原子操作或用同一把锁保护共享更新。"),
         (r"其中|多项|一致性|多个|一起改|同时保护|只锁",
          "跨多个共享字段维持一致性时，所有访问相关状态的路径必须遵循同一同步约定。可以用一把共同的锁覆盖整个临界区，只保护部分状态不能保证整体一致。"),
         (r"锁序|顺序|死锁|循环等待",
          "多个线程按统一的全局顺序获取资源、逆序释放，避免形成循环等待。也可缩小锁范围，避免持有一个锁时再请求其他锁。"),
     )),
    (r"传感器|测量值|温度|读数|采样值|采样点|滑动平均",
     r"高|突|过滤|滤波|毛刺|噪声|平滑|跳|异常|误报",
     "测量滤波与验证", "https://docs.scipy.org/doc/scipy/reference/generated/scipy.signal.medfilt.html", (
         (r"尖峰|毛刺|滤|跳|离群|异值|噪声",
          "孤立尖峰可用奇数点滑动中值抑制。例如最近三点排序取中间值，一次极端读数不易带偏结果。保留原始值，区分持续变化和单点异常。"),
         (r"窗口|滑动|均值|平均|大小|平滑",
          "滑动平均增大窗口可平滑独立随机噪声，但阶跃响应变慢。窗口要按采样周期和允许响应延迟选择，不宜一味增大。"),
         (r"突然|告警|报警|跟着|变化太快|实时性",
          "真实阶跃与单个尖峰要区分。慢速平滑值供显示，报警另用原始值或短窗快速判定，可要求连续少量样本越限以减少误触发，并核对最坏响应时间。"),
         (r"统计|分开|对比|实验|测试|衡量|评价",
          "用同一采样率回放有标注的正常信号、单点干扰与真实阶跃。无事件时按单位时间统计误报警次数，真实事件按触发时间减越限时刻计算延迟分布，另报漏检率。"),
     )),
)


# 仅在没有传输方式线索时解释短读的可能性。报文协议和消息队列可能保留边界。
_NAMED_TRANSPORT = re.compile(
    r"[A-Za-z]{2,}|串口|串行|并口|总线|协议|网卡|以太网|套接字|网络|数据报|报文|"
    r"消息队列|中间件|蓝牙|无线|网口|串行口|数据帧|分组交换|中断|寄存器|硬件|数据库|文件", re.I)


SHORT_READ_GUIDE = ("先确认接口是否保留消息边界。如果提供的是字节流，一次读到多少跟到达时机、请求长度和超时有关，"
                "未必正好对应一条消息。先缓存各次读取的内容，按约定的长度或分隔符取出完整消息，余下部分留待下次拼接。"
                "如果接口保留消息边界，应按接口约定检查接收缓冲容量和截断标志。")

def _possible_short_read(text):
    return (re.search(r"消息|数据|字节", text) and re.search(r"接收|接到|收到|收取|读|接完|收完", text)
            and re.search(r"几次|多次|分批|分段|分块|分开|分成|分[两三四五六七八九十\d]+次|"
                          r"[两三四五六七八九十\d]+次.{0,8}(?:完整|收完|读完)|不完整|读不完|收不完|只.{0,5}一部分", text))


def technical_notes(question, focus=""):
    terms = set(re.findall(r"(?<![A-Za-z])(?:UART|SPI|DMA)(?![A-Za-z])", question.upper()))
    if re.search(r"(?<![a-z0-9])RS[ -]?485(?![0-9])", question, re.I):
        terms.add("RS-485")
    if re.search(r"(?<![A-Z])I[2²I]C(?![A-Z])", question, re.I):
        terms.add("I2C")
    found = [(key, *_NOTES[key]) for key in _NOTES if key in terms]
    text = "\n".join(item[1] for item in found)
    refs = "\n".join(f"内置技术参考 · {'TI' if key=='RS-485' else 'NXP' if key=='I2C' else 'Microchip'} {key}\n{note}\n{url}" for key,note,url in found)
    # 只有当前问题有对应小节时，才优先选它。避免把历史中提到的其他主题
    # （比如上游的传输协议）整篇带进来，冲淡当前问题。
    matched = []
    for subject, facet, title, link, passages in _TOPICS:
        if re.search(subject,question,re.I) and re.search(facet,question):
            relevant = [note for tag,note in passages if re.search(tag,focus or question,re.I)]
            direct = bool(focus and re.search(subject,focus,re.I))
            body = "".join(relevant or [p[1] for p in passages])
            matched.append((direct, bool(relevant),title,body,link))
    if matched:
        closest = max(item[:2] for item in matched)
        for direct, specific, title, body, link in matched:
            if (direct,specific) == closest:
                text = (body+"\n"+text).strip()
                refs = (f"内置技术参考 · {title}\n{body}\n{link}\n"+refs).strip()
    if not text and not _NAMED_TRANSPORT.search(question) and _possible_short_read(focus or question):
        text = SHORT_READ_GUIDE
        refs = "内置技术参考 · 读取长度与消息边界\n" + text + "\nhttps://pubs.opengroup.org/onlinepubs/9799919799/functions/read.html"
    return text, refs


_COUNT = re.compile(
    r"(?:请问|请计算|计算一下|帮我算一下)?"
    r"(?:(?:一|1)个?字节(?:按|是|为|等于)8(?:位|比特)(?:计算)?[，,]?)?"
    r"(?P<n>[0-9]{1,15})个?(?P<unit>字节|比特|位|[Bb]ytes?|[Bb]its?|[Bb])"
    r"(?:换算成|折合|转换成|等于|相当于|共有|共|有|是|=)?(?:多少|几)?个?"
    r"(?P<target>字节|比特|位|[Bb]ytes?|[Bb]its?|[Bb])(?:是多少|有多少)?[?？。]?"
)


def unit_check(question):
    """仅接受单一、无歧义的字节和位换算，排除带速率、帧开销等附加条件的题。"""
    match=_COUNT.fullmatch(re.sub(r"\s+", "", question))
    if not match:
        return None
    def is_byte(word):
        return word in ("B","字节") or word.lower().startswith("byte")
    to_bits=is_byte(match["unit"])
    if to_bits==is_byte(match["target"]):
        return None
    n=int(match["n"])
    result=str(n*8) if to_bits else format(Decimal(n)/8,"f")
    src,dst,op=("字节","位","×") if to_bits else ("位","字节","÷")
    return result,dst,f"{n} {src}等于 {result} {dst}。每个字节有 8 位，计算为 {n} {op} 8 = {result}。"


def checked_conversion(check,answer):
    expected,unit,formula=check
    pattern=r"位|比特|[Bb]its?|b" if unit=="位" else r"字节|[Bb]ytes?|B"
    # 排除 bits/s、bytes/s、位/秒等速率单位，否则错误换算会被当成正确值放行。
    values=re.findall(
        r"(?<![\d.,+-])(\d{1,20}(?:\.\d+)?)\s*(?:"+pattern+r")"
        r"(?![A-Za-z/]|\s*(?:/|[Pp]er\b|每秒))", answer)
    if values and all(Decimal(v)==Decimal(expected) for v in values):
        return answer
    return formula
