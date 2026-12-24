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


# 各小节按“对象、当前知识点、可省略对象时的具体线索”匹配。
# 问题范围可能还含前几轮，不能仅因上文出现过某个接口就复述它的全部资料。
_UART = r"(?<![a-z])US?ART(?![a-z])|串口|异步串行|串行口|串行异步|USB\s*转\s*TTL"
_PARITY = (r"奇偶校验|奇校验|偶校验|奇偶位|parity bit|"
           rf"(?:{_UART}).{{0,16}}校验位|校验位.{{0,16}}(?:{_UART})")
_PRINT = r"调试输出|打印|日志|printf|printk"
_RTOS = r"(?<![a-z])(?:Free)?RTOS(?![a-z])|实时操作系统|抢占式调度"
_INVERSION = r"优先级(?:反转|翻转|倒置|反置|继承)|priority (?:inversion|inheritance)"
_WDT = (r"看门狗|(?<![a-z])(?:[TIW]?WDT|[IW]WDG|watchdog)(?![a-z])|"
        r"(?:中断|任务|定时器|单片机).{0,12}喂狗|喂狗.{0,12}(?:中断|任务|定时器|单片机)")
_ADC = r"(?<![a-z])ADC(?![a-z])|模数转换|模数采样|模拟信号|采样定理|奈奎斯特|抗混叠"
_BUTTON = r"按键|按钮|触点|机械开关|按下.{0,4}(?:松开|释放)"
_BOUNCE = r"消抖|去抖|防抖|抖动|弹跳|毛刺|连击|误触发|重复触发|触发.{0,4}次|按一次.{0,6}(?:次|多|重复)"
_ISR = r"(?:中断|ISR\s*)(?:服务(?:函数|程序)?|处理函数|回调)?(?:里|中|内)?"
_NO_WAIT = r"(?:不想|不能|不可|不允许|不要|不希望|禁止|避免)"
_ISR_LIMIT = (rf"(?:{_NO_WAIT}(?:在|让)?\s*{_ISR}|{_ISR}{_NO_WAIT})"
              r"(?:用|做|调用)?(?:忙等|等待|延时|延迟|阻塞|delay)")
_ISR_FOLLOW = rf"^(?:那(?:么)?|如果|要是|假如|请问|在|我|[，,\s])*{_ISR_LIMIT}"
_HARDWARE = r"硬件|施密特|(?<![a-z])RC(?![a-z])|消抖电路"
_IMAGE = r"(?:图像|图片|照片|位图|原图|截图|图标|相片|画面)"
_DOWNSCALE = r"(?:下采样|降采样|缩小|缩图)"
_FINE_DETAIL = r"小字|文字|细节|笔画|字号|字形|纹理|细线|清晰度|可读性|锐化"
_K = r"(?:[1-9]\d*|[一二三四五六七八九十百千万两]+|k)"
_TOP_K = (rf"(?<![a-z])top[ _-]*{_K}(?![a-z\d])|最[大小高低]的?{_K}(?:个|条|项|名|位|行)|"
          rf"前{_K}(?:项|条|名|位|个).{{0,8}}(?:数值|数据|分数|记录|元素)|第{_K}[大小]")
_TIES = r"并列|同分|同名次|名次相同|相同的值|分数相同|相等的元素|重复值"
_BJT = r"三极管|双极型晶体管|(?<![a-z])(?:BJT|NPN|PNP)(?![a-z])"
_MOS = r"(?<![a-z])(?:[NP]?MOS\s*(?:FET|管)|[NP]MOS)(?![a-z])|绝缘栅场效应管"
_ADI = "https://www.analog.com/"
_ESP = "https://docs.espressif.com/projects/esp-idf/en/stable/esp32/api-reference/"
_TRANSISTOR = ("https://toshiba.semicon-storage.com/eu/semiconductor/knowledge/faq/"
               "mosfet_common/what-is-a-transistor.html")
_OTHER_SUBJECT = re.compile(
    r"(?<![a-z])(?:I[2²I]C|SPI|RS[- ]?(?:232|422|485)|CAN|USB|Ethernet|TCP|UDP|HTTP[S]?|"
    r"Linux|Windows|Android|Redis|SQL)(?![a-z])|以太网|网络协议|心跳包|相机|摄像头", re.I)

_CONCEPTS = (
    (r"谐振|品质因数|品质因素|Q\s*值", r"谐振|品质因数|电路|滤波|频率|带宽", r"带宽|通带|越高|越低|选择性",
     "谐振与品质因数", "https://www.analog.com/en/resources/glossary/q-factor.html",
     "Q 是品质因数，反映谐振的尖锐程度。以二阶带通电路为例，Q 等于中心频率除以 3 dB 带宽。中心频率相同时，Q 越高，带宽越窄。"),
    (r"串口|串行|通信|UART", r"地电位|地环路|隔离", r"地电位|地环路|隔离",
     "通信隔离", "https://www.analog.com/en/resources/analog-dialogue/articles/digital-isolators-protect-rs232-bus.html",
     "地电位差大时直接共地可能引入环流。可采用信号隔离并为隔离侧提供独立电源，核对隔离耐压和接口额定范围。"),
    (r"两把锁|多个锁|多把锁|锁顺序|锁序|死锁|持锁|拿锁|加锁", r"顺序|卡|互相|阻塞|等待|死锁|超时", r"顺序|不放|释放|超时|一直等",
     "锁顺序与等待", "https://www.postgresql.org/docs/current/explicit-locking.html#LOCKING-DEADLOCKS",
     "两个执行单元各持一把锁再等对方的锁，就会循环等待。所有路径都按同一全局顺序拿锁，可避免这类死锁。"
     "若持锁者迟迟不释放，仍会阻塞，应缩短临界区，检查异常路径是否释放锁，设定超时并安全回退。"),
    (r"HTTP|If-Range|Content-Range|分段下载|断点续传|下载.{0,16}(?:断网|中断|断开|超时|重连|续下)",
     r"范围请求|区间请求|字节范围|下载.{0,16}(?:断网|中断|断开|超时|重连|续下)|断点|分段下载|续传|Range|206",
     r"换掉|更新|替换|改变|版本|有效|修改|分段|续传|重下|校验|一致|支持|ETag|206",
     "HTTP 范围请求语义", "https://www.rfc-editor.org/rfc/rfc9110.html#section-14",
     "若用 HTTP，N 为已连续保存的字节数。GET 带 Range: bytes=N-，可用原强 ETag 作 If-Range。"
     "仅在版本一致且单段 206 的 Content-Range 起点为 N 时追加。200 整份另写，不能推断版本变化或不支持。"
     "Accept-Ranges 仅是提示。"),
    (rf"{_IMAGE}.{{0,12}}{_DOWNSCALE}|{_DOWNSCALE}.{{0,12}}{_IMAGE}|缩略图|(?:降低|调低)分辨率",
     _FINE_DETAIL, _FINE_DETAIL,
     "缩图与细节保留", "https://scikit-image.org/docs/stable/api/skimage.transform.html#skimage.transform.resize",
     "缩图前按目标采样率低通抗混叠，再重采样。过度平滑会合并细线，按最终显示尺寸检查笔画能否分辨。"
     "从原图生成目标图，必要时减小缩小幅度或单独展示局部。位图插值放大再缩回不增加原始信息，"
     "锐化也不能恢复丢失的细节。没有通用的字号或逐级缩放倍数。"),
    (_TOP_K, _TIES, _TIES,
     "顺序统计与边界并列", "https://docs.python.org/3/library/heapq.html#heapq.nlargest\n"
                        "https://pandas.pydata.org/docs/reference/api/pandas.DataFrame.nlargest.html",
     "按记录排名时重复值也占名次。用容量 K 的堆求第 K 项的阈值，取最大用小顶堆，取最小反之。"
     "再扫原数据，只找边界并列用等于阈值，若要包含前面的名次则输出达到或优于阈值的每条记录。"
     "固定K只追加时，第K大阈值不降，第K小不升。替换堆顶后阈值未必改变，不能据此清空并列记录。"
     "可重读时工作内存 O(K)，输出可达 O(n)。不可重读可先落盘再扫，禁止外存时最坏需暂存 O(n) 条。"),
    (r"数据库|事务|转账|扣款", r"原子性|提交失败|回滚|转账|扣款", r"回滚|原子性|部分成功",
     "事务原子性", "https://www.postgresql.org/docs/current/tutorial-transactions.html",
     "同一数据库里把扣款和入账放在同一个事务，检查余额和两次更新的影响行数。全成功才提交，否则整体回滚。跨服务时不能只依赖单库事务。"),
    (r"网站|服务端|服务器|接口|限流|过载|流量", r"压垮|打满|过载|洪峰|突发|限流|流量|保护|削峰|涌入", r"限流|超额|超过|拥塞|拒绝|降级",
     "服务过载保护", "https://sre.google/sre-book/handling-overload/",
     "先按压测容量限制并发，入口按调用方限流，给核心请求预留资源。队列必须有界，超额请求尽早拒绝或降级，客户端退避重试，防止重试放大过载。"),
    (r"请求|提交|转账|扣款|订单|网站|接口", r"幂等|重复提交|重复请求|重复扣|重试|反复点|多次点击|同一[笔条个].{0,14}(?:再|又|重发|发送|发了)",
     r"幂等|重复|重试|反复点|连点|(?:又|再|重新).{0,14}(?:发|提交|下单)|同一[笔条个].{0,14}(?:重发|发送|发了)",
     "幂等请求", "https://docs.aws.amazon.com/wellarchitected/latest/reliability-pillar/rel_prevent_interaction_failure_idempotent.html",
     "为同一次业务操作生成唯一幂等键，重试沿用同一键。服务端用唯一约束原子去重，记录处理状态和结果。已完成则返回原结果，同键不同参数应拒绝。"),
    (r"数字滤波|软件滤波|软件.{0,5}(?:滤掉|滤除|过滤)", r"高频|低通|带外|采样", r"软件滤除|软件滤掉",
     "数字滤波的条件", _ADI+"media/en/training-seminars/tutorials/mt-002.pdf",
     "如果采样时还没有混叠，可以在数字域滤掉带外高频。但已经折叠到目标频带的干扰无法靠事后滤波分离，必须在采样前限制输入带宽。"),
    (_UART, r"接线|连线|接法|接收线|发送线|几根线|几条线|怎么接|如何接|怎么连|电平|地线|共地|接地|GND|TXD?.{0,6}RX|RXD?.{0,6}TX",
     r"共地|接地|地线|GND|TXD?.{0,6}RX|RXD?.{0,6}TX|电平.{0,6}兼容",
     "单端 UART 接线", "https://www.raspberrypi.com/documentation/microcontrollers/debug-probe.html",
     "非隔离、单端逻辑电平 UART 通常交叉连接 TX 和 RX，并连接 GND 作为共同电压参考。"
     "接线前核对双方 IO 电平和耐压，不兼容时需电平转换。"),
    (_UART + r"|波特率", r"乱码|帧错误|错帧|采样偏|波特率.{0,12}(?:误差|不匹配|不一致|不相同|不同|不一样|偏差|容差|偏快|偏慢|偏移|对不上)|"
     r"(?:时钟|频率|收发速率).{0,6}(?:精度|误差|不同|偏差)",
     r"乱码|帧错误|错帧|位周期|时钟偏差|波特率|采样偏|只差|差一点|收到正确|验证.{0,6}接收|正确接收|两(?:端|边).{0,6}(?:速度|速率|快慢)",
     "UART 时钟偏差", _ADI+"en/resources/technical-articles/determining-clock-accuracy-requirements-for-uart-communications.html",
     "UART 在起始位重新对时。收发波特率不一致时，一帧内采样点逐位偏移，偏得太多会读错数据或停止位。"
     "先核对帧格式，再测位宽与实际波特率。允许误差取决于帧长和接收器。"),
    (_PARITY, _PARITY,
     r"翻转|位错|错.{0,4}位|漏检|纠错|检错|偶数|奇数",
     "奇偶校验", _MICROCHIP+"GUID-09746E70-A26B-4669-B803-2A1D0E0F7E70-en-US-19/GUID-0E513134-A72C-4F19-A8EA-7558C1FE7357.html",
     "数据位连同校验位一起数，偶校验让 1 的总数为偶数，奇校验让它为奇数。"
     "同组内有奇数位翻转就能检出，偶数位翻转会漏检。单个校验位不能定位或纠正错误。"),
    (_PRINT, _UART + r"|中断|实时性|实时任务|控制周期|实时系统|单片机|RTOS|嵌入式|ISR|MCU",
     r"实时性|中断里|控制周期|缓冲区满|异步输出|打印太多",
     "实时任务与调试输出", "https://docs.zephyrproject.org/latest/services/logging/index.html",
     "同步打印会把格式化和等待输出的时间算进任务耗时，可能扰乱实时性。"
     "关键路径只记录时间戳和必要参数，让后台任务格式化并输出。队列满时按策略丢弃并计数，实测最坏延迟。"),
    (_RTOS, r"调度|就绪|时间片|抢占|优先级|饿死|得不到执行|一直运行|一直跑",
     r"时间片|抢占|同优先级|就绪|任务.{0,6}饿死",
     "FreeRTOS 单核调度", "https://www.freertos.org/Documentation/02-Kernel/02-Kernel-features/01-Tasks-and-co-routines/04-Task-scheduling",
     "单核 FreeRTOS 开启抢占时，最高优先级的就绪任务先运行。开启时间片后，同优先级的就绪任务可按节拍轮转。"
     "持续就绪的高优先级任务会饿死低优先级任务，等待事件时应阻塞。"),
    (_INVERSION + r"|互斥量|互斥锁|mutex|低优先级.{0,8}(?:持|占|拿|锁)",
     _INVERSION + r"|二值信号量|持锁|高优先级.{0,10}(?:等|阻塞|被卡)|中优先级|临时提|继承优先级",
     r"二值信号量|中优先级|持锁者|临时提|继承优先级",
     "优先级反转与继承", "https://github.com/FreeRTOS/FreeRTOS-Kernel-Book/blob/main/ch08.md",
     "低优先级任务持锁，高优先级任务等锁，中优先级任务又抢占持锁者，导致高优先级任务被间接拖延。"
     "FreeRTOS 互斥量可临时提高持锁者优先级以缓解反转。二值信号量没有这种继承机制。"),
    (r"任务|线程|进程|服务实例", r"存活|活着|健康检查|活性检测|进度监控|心跳超时", r"不同周期|各自的周期|健康检查",
     "任务存活检测", _ESP+"system/wdts.html",
     "我会让各任务完成有效工作后更新进度计数和时间戳，按各自的运行周期、最长处理时间和调度余量设截止时间。"
     "监控端逐项检查是否按期推进，超时记录卡住的任务。仅检查进程存在可能漏掉死循环。"),
    (_WDT, r"任务|定时|周期|刷新|超时|心跳|卡死|死循环|喂狗|喂看门狗|复位|中断|原理|什么是|是什么|什么用|监控|检测|存活|如何喂|怎么喂",
     r"心跳|喂狗|任务.{0,6}(?:卡死|存活|超时)|中断.{0,8}喂",
     "任务看门狗", _ESP+"system/wdts.html",
     "看门狗在未按期刷新时触发告警或复位。让每个关键任务在完成有效工作后报告进度，全部按期更新才喂狗。"
     "定时中断无条件喂狗可能掩盖任务卡死，超时应覆盖正常最坏耗时和调度延迟。"),
    (_ADC + r"|采样.{0,16}(?:混叠|信号带宽|最高频率|低通滤波)|(?:混叠|信号带宽|最高频率|低通滤波).{0,16}采样",
     r"混叠|折叠|奈奎斯特|采样定理|采样频率|采样率|采样速率|信号带宽|最高频率|几倍|低通滤波|采样前.{0,4}滤波",
     r"采样频率|采样率|混叠|信号带宽|模拟低通|数字滤波|采样后.{0,5}滤波",
     "基带采样与抗混叠", _ADI+"media/en/training-seminars/tutorials/mt-002.pdf",
     "普通基带采样时，采样率应高于目标最高频率的两倍，并给模拟低通滤波器留出过渡带。"
     "在 ADC 采样前衰减带外分量。一旦混叠进目标频带，事后数字滤波无法区分重叠的分量。"),
    (_ADC, r"采样时间|采样电容|采样周期数|采样保持|源阻抗|高阻|充电|建立时间|切换通道",
     r"采样电容|源阻抗|采样时间|高阻源|切换通道",
     "ADC 输入建立时间", "https://www.st.com/resource/en/application_note/an2834-how-to-optimize-the-adc-accuracy-in-the-stm32-mcus-stmicroelectronics.pdf",
     "以 STM32 的采样保持电路为例，信号源阻抗越高，采样电容建立到目标电压越慢。"
     "采样窗口太短会带来误差，可延长采样时间、降低源阻抗或加缓冲，再核对采样吞吐量。"),
    (_BUTTON, _BOUNCE, r"软件(?:呢|去抖|消抖|实现|处理)|消抖|去抖|抖动|弹跳|重复触发|松开|按下|误触发|" + _ISR_FOLLOW,
     "按键软件消抖", "https://docs.arduino.cc/built-in-examples/digital/Debounce",
     "机械触点抖动会把一次按键变成多个边沿。周期读取引脚，电平变化就重新计时，稳定达到消抖时间后才更新状态。"
     "仅在确认状态变化时上报一次，按下和松开都要处理。"),
    (_BUTTON, _HARDWARE, _HARDWARE,
     "按键硬件消抖", "https://www.ti.com/lit/ab/scea094/scea094.pdf",
     "RC 网络平滑机械触点产生的短脉冲，施密特触发器用不同的上升和下降门限整形慢边沿。"
     "按实测抖动时长和允许响应延迟选择时间常数。"),
    (_BJT, r"工作|原理|驱动|限流|基极|集电极|开关|截止|饱和|放大|区别|不同|对比|怎么选|什么是",
     r"基极|集电极|饱和压降",
     "双极型三极管", _TRANSISTOR,
     "NPN 和 PNP 三极管的偏置极性相反。以 NPN 低端开关为例，基极串电阻限流，截止时关断，驱动足够时饱和导通。"
     "放大区集电极电流近似为基极电流乘以电流增益，饱和时还受负载限制。"),
    (_MOS, r"工作|原理|驱动|栅极|导通|开关|阈值|场效应|区别|不同|对比|怎么选|什么是|VGS|RDS",
     r"栅极|栅源|导通电阻|VGS|RDS",
     "MOSFET 栅极驱动", "https://www.ti.com/lit/an/slva315/slva315.pdf",
     "增强型 N 沟道 MOSFET 靠栅源电压控制导通。阈值电压只表示开始导电，选开关管要查实际驱动电压下的导通电阻。"
     "栅极切换时仍需充放电电流。"),
    (r"(?<![a-z])RC(?![a-z])|电阻.{0,4}电容|电容.{0,4}电阻",
     r"低通|高通|截止频率|转折频率|带宽|滤波器", r"截止频率|转折频率",
     "一阶 RC 滤波", _ADI+"media/en/training-seminars/design-handbooks/basic-linear-design/chapter8.pdf",
     "理想信号源、输出近似空载时，串联电阻和电容，取电容两端电压为低通，取电阻两端电压为高通。"
     "一阶截止频率 fc = 1/(2πRC)，此处幅值约为通带的 0.707 倍。"),
)


def _concept_notes(question, current):
    # 精确的履历或实测数据仍由资料和原有个人事实检查决定。
    if re.search(r"你(?:们|的|当时|实际|本人|自己|做过|用过)|简历|毕业设计|毕设|实习|项目里|项目中|实测|当时", current):
        return []
    matches = []
    for subject, detail, follow, title, url, note in _CONCEPTS:
        direct = bool(re.search(subject, current, re.I))
        if direct:
            if not re.search(detail, current, re.I):
                continue
        elif (current == question or not re.search(subject, question, re.I)
              or not re.search(follow, current, re.I)):
            continue
        if title == "HTTP 范围请求语义":
            if re.search(r"S?FTP|蓝牙|串口|CAN总线|TFTP|UDP|自定义协议|断点上传", question, re.I):
                continue
            if not direct and not re.search(detail, question, re.I):
                continue
            if (re.search(r"不支持|不接受|不提供|不允许|被忽略|拒绝分段", current)
                    and not re.search(r"If-Range|ETag|Last-Modified|HEAD", current, re.I)):
                note = ("若已确定 HTTP 不支持范围下载，直接整份下载到新临时文件，完整校验后再替换，不追加旧片段。"
                        "如有可信的预期摘要，可计算整份文件的摘要进行比对。强 ETag 是版本验证器，不等同于文件摘要。"
                        "单次 200 或缺少 Accept-Ranges 不足以证明服务器不支持。")
                url += "\nhttps://www.rfc-editor.org/rfc/rfc9110.html#section-8.8.3"
            else:
                note += "If-Range 禁用弱标签。仅在没有实体标签且日期是强验证器时才可用 Last-Modified。"
                url += "\nhttps://www.rfc-editor.org/rfc/rfc9110.html#section-13.1.5"
        if subject == _TOP_K and re.search(r"SQL|数据库|分组|窗口函数|频次|频率|出现次数|去重后|不同的值", question, re.I):
            continue
        if subject.startswith(_UART) and re.search(r"RS[- ]?(?:232|422|485)|(?<![a-z])CAN(?![a-z])|差分", current, re.I):
            continue
        if subject == _BUTTON:
            if re.search(r"网页|前端|浏览器|JavaScript|DOM|Vue|React|提交表单", current if direct else question, re.I):
                continue
            if not direct and re.search(r"任务|线程|调度|串口|接收|发送|DMA|其他中断|定时器?中断|看门狗|打印|缓冲", current, re.I):
                continue
            if not re.search(_BOUNCE, current if direct else question):
                continue
            if detail == _BOUNCE and re.search(_HARDWARE, current, re.I) and "软件" not in current:
                continue
            if detail == _BOUNCE and re.search(_ISR_LIMIT, current, re.I):
                note = ("按键中断只清中断标志、通知后台就返回，不在中断里等。主循环周期读取引脚，"
                        "每次电平变化就重新计时，连续稳定达到消抖时间后才更新确认状态。"
                        "只在确认状态改变时上报一次，按下和松开都要处理。")
                url += "\nhttps://docs.arduino.cc/language-reference/en/functions/external-interrupts/attachInterrupt/"
        # 继承与反转比常规调度更具体。
        if subject == _RTOS and re.search(_INVERSION + r"|互斥|持锁", current, re.I):
            continue
        # 按本轮的具体关注点缩短资料。主问未给出的前提必须保留。
        if title == "锁顺序与等待":
            if re.search(r"顺序|锁序", current):
                note = "只要所有路径按同一全局顺序拿锁，就能避免这类循环等待。但持锁时间过长仍会阻塞其他线程。"
            elif re.search(r"不放|不释放|超时", current):
                note = "持锁者迟迟不释放会持续阻塞等待者。检查异常路径能否释放锁，缩短临界区，等待方设定超时并安全回退。"
        if title == "优先级反转与继承" and re.search("继承|inheritance", current, re.I):
            note = ("高优先级任务等待互斥量时，持锁的低优先级任务临时继承更高的优先级，减少中优先级任务的抢占，"
                    "让持锁者尽快执行完临界区并释放互斥量。FreeRTOS 的二值信号量没有这种继承机制。")
        if title == "奇偶校验" and re.search("翻转|位错|漏检", current):
            note = "同一校验组内偶数位翻转会漏检，因为 1 的数量奇偶性不变。奇数位翻转则能检出，但不能仅靠校验位定位错误。"
        if title == "UART 时钟偏差" and not direct:
            note = "偏差足够小时仍可能正确接收。UART 每帧用起始位重新对时，只要累积偏差没有让采样点越出有效区间就行。容限要按帧长和接收器核算。"
            if re.search("接收|收到|正确|验证|怎么测", current):
                note = "仍有可能正确接收，但不能只靠一次收对来判断。用已知数据连续发送，测量两端位宽和帧末采样偏差，再检查误码和帧错误。"
        matches.append((direct, note, title, url))
    if not matches:
        return []
    best = any(item[0] for item in matches)
    return [item[1:] for item in matches if item[0] == best][:2]


_TOPICS = (
    (r"数据表|数据库|表中|表里|张表|SQL|主键|记录|行号函数|ROW_NUMBER",
     r"重复|去重|每组|组内|分组|每一组|最新|第一条|并列",
     "分组与窗口函数", "https://www.postgresql.org/docs/current/tutorial-window.html", (
         (r"重复|去重", "先确定业务上哪些列相同才算重复。按这些列 GROUP BY，用 HAVING COUNT(*) > 1 筛出重复组，需要明细时再按分组键关联原表。"),
         (r"最新|每组|每一组|组内|第一条|保留", "用 ROW_NUMBER() OVER (PARTITION BY 分组键 ORDER BY 时间 DESC, 唯一键 DESC) 编号，在外层只取行号为 1 的记录。"),
         (r"并列|同一时间|时间.{0,6}(?:一样|相同|重复)|相同时间", "时间相同要先约定取舍规则。只留一条可追加唯一键作为第二排序条件，保证结果稳定。要保留全部并列第一就仅按时间用 RANK()，筛出排名 1。"),
     )),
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
    # 省略主语的追问可以借上题，点名其他接口或系统时只查当前题。
    if (focus and question != focus and _OTHER_SUBJECT.search(focus)
            and not re.search(r"相比|对比|比起|区别|差别|异同|和它|与它", focus)
            and any(re.search(section[0], question, re.I) for section in _CONCEPTS)):
        question = focus
    concepts = _concept_notes(question, focus or question)
    if concepts:
        text = "\n".join(note for note, _, _ in concepts)
        refs = "\n".join(f"内置技术参考 · {title}\n{note}\n{url}" for note, title, url in concepts)
        return text, refs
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
