"""本地双机位伴读：电脑端发布当前问答，同一局域网内的手机查看/朗读/远程截图。

只监听一个私有地址，随机令牌，无外网资源；服务器默认关闭，退出即销毁。
"""
from copy import deepcopy
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import ipaddress
from queue import Empty, Queue
import hmac
import json
import secrets
import socket
import ssl
import threading
import time
from urllib.parse import parse_qs, urlsplit

MAX_UPLOAD = 8 * 1024 * 1024
MAX_ASK = 4000
MAX_DRAIN = 32 * 1024 * 1024
_LAN_NETWORKS = tuple(ipaddress.ip_network(net) for net in (
    "10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16", "169.254.0.0/16", "100.64.0.0/10"))


def _usable_lan_ip(address):
    try:
        value = ipaddress.ip_address(str(address))
    except ValueError:
        return False
    return value.version == 4 and any(value in net for net in _LAN_NETWORKS)


def is_loopback(address):
    try:
        return ipaddress.ip_address(str(address)).is_loopback
    except ValueError:
        return False


def lan_ip():
    """读取默认路由对应的本机地址；不发送数据、不访问外网。"""
    for target in (("10.255.255.255", 1), ("192.0.2.1", 1)):
        try:
            sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
            try:
                sock.connect(target)
                address = sock.getsockname()[0]
            finally:
                sock.close()
            if address and _usable_lan_ip(address):
                return address
        except OSError:
            continue
    try:
        for address in socket.gethostbyname_ex(socket.gethostname())[2]:
            if address and _usable_lan_ip(address):
                return address
    except OSError:
        pass
    return "127.0.0.1"


def _default_state():
    return {"question": "", "short": "", "answer": "", "detail": "", "more": "", "extra": "",
            "position": "", "route": "", "heard": "", "origin": "", "busy": False, "done": False, "speech": "", "speech_key": ""}


def _clean_state(state):
    result = _default_state()
    for key, default in result.items():
        value = state.get(key, default)
        if isinstance(default, bool):
            result[key] = bool(value)
        else:
            result[key] = str(value or "")[:6000]
    return result


class CompanionServer:
    def __init__(self, token=None, host=None, port=0, allow_remote=False, tls_dir=None,
                 *, allow_plain_lan=False):
        self.token = token or secrets.token_urlsafe(18)
        self.host = host or lan_ip()
        if self.host == "localhost":
            self.host = "127.0.0.1"
        if not is_loopback(self.host):
            if not _usable_lan_ip(self.host):
                raise ValueError("双机位仅支持明确的本机回环或局域网地址")
            if tls_dir is None and not allow_plain_lan:
                raise PermissionError("未确认使用明文局域网伴读，未启动监听")
        self.receiver = None
        self.command = ""
        self.command_no = 0
        self.command_ack = 0
        self.command_ack_at = 0.0
        self.command_blocked = None
        self._commands = []
        self.secure = tls_dir is not None
        if self.secure:
            tls = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
            tls.load_cert_chain(tls_dir/"cert.pem",tls_dir/"key.pem",password="")
        self.httpd = ThreadingHTTPServer((self.host, port), _Handler)
        if self.secure:
            self.httpd.socket=tls.wrap_socket(self.httpd.socket,server_side=True,do_handshake_on_connect=False)
        self.httpd.daemon_threads = True
        self.httpd.companion = self
        self.port = int(self.httpd.server_address[1])
        self._thread = None
        self._state = _default_state()
        self._rev = 0
        self._started = time.monotonic()
        self._last_seen = 0.0
        self._events = Queue(maxsize=32)
        self._lock = threading.Lock()
        self._allow_remote = self.secure and bool(allow_remote)
        self._stopped = False

    @property
    def url(self):
        scheme="https" if self.secure else "http"
        return f"{scheme}://{self.host}:{self.port}/s/{self.token}"

    @property
    def connected(self):
        return time.monotonic() - self._last_seen < 4.0

    @property
    def allow_remote(self):
        return self._allow_remote

    def set_remote(self, enabled):
        with self._lock:
            self._allow_remote = self.secure and not self._stopped and bool(enabled)
            if not self._allow_remote:
                # 关闭远程操作即撤销尚未执行的事件，重新开启后不能补跑旧请求。
                while True:
                    try:
                        self._events.get_nowait()
                    except Empty:
                        break

    def set_receiver(self,receiver):
        with self._lock:
            if receiver is not None and (not self.secure or self._stopped):
                raise PermissionError("手机收音要求已开启的 HTTPS 伴读服务")
            if self.receiver:
                self.receiver.close()
            self.receiver=receiver

    def send_command(self,command):
        if self.secure and not self._stopped and command in ("up","down","read","stop","top"):
            with self._lock:
                self.command=command
                self.command_no+=1
                self._commands.append((self.command_no,command))
                self.command_blocked=None

    def acknowledge(self, number, ok=True, reason=""):
        """按顺序登记手机处理结果；成功和明确未执行都推进游标，未执行不会冒充成功。"""
        with self._lock:
            if not 0 <= number <= self.command_no:
                return False
            if number == 0 or number <= self.command_ack:
                return True
            if not self._commands or self._commands[0][0] != number:
                return False
            _pending_no, action = self._commands.pop(0)
            self.command_ack = number
            self.command_ack_at = time.monotonic()
            if ok:
                self.command_blocked = None
            else:
                self.command_blocked = {
                    "number": number,
                    "action": action,
                    "reason": str(reason or "手机端未执行")[:80],
                }
            return True

    def start(self):
        if self._thread and self._thread.is_alive():
            return
        self._thread = threading.Thread(target=self.httpd.serve_forever, kwargs={"poll_interval": 0.2},
                                        name="CompanionHTTP", daemon=True)
        self._thread.start()

    def stop(self):
        self._stopped = True
        self.set_remote(False)
        self.set_receiver(None)
        if self._thread and self._thread.is_alive():
            self.httpd.shutdown()
        try:
            self.httpd.server_close()
        except Exception:
            pass
        if self._thread and self._thread is not threading.current_thread():
            self._thread.join(timeout=2)
        self._thread = None

    def set_state(self, state):
        clean = _clean_state(state)
        with self._lock:
            if clean != self._state:
                self._state = clean
                self._rev += 1

    def snapshot(self):
        with self._lock:
            value = deepcopy(self._state)
            value["rev"] = self._rev
            value["allow_remote"] = self._allow_remote
            value["online"] = self.connected
            r=self.receiver
            value["audio_ticket"]=r.ticket if r and not r.closed.is_set() else ""
            value["audio_role"]=r.role if r else ""
            value["command"]=self.command
            value["command_no"]=self.command_no
            value["command_ack"]=self.command_ack
            value["commands"]=[list(item) for item in self._commands]
            value["command_blocked"]=deepcopy(self.command_blocked)
            return value

    def touch(self):
        self._last_seen = time.monotonic()

    def emit(self, *event):
        with self._lock:
            if event and event[0] in ("capture", "ask", "upload","navigate") and not self._allow_remote:
                return False
            try:
                self._events.put_nowait(event)
                return True
            except Exception:
                return False

    def pull_events(self, limit=8):
        result = []
        while len(result) < limit:
            try:
                result.append(self._events.get_nowait())
            except Empty:
                break
        return result

    def _authorized(self, supplied):
        return bool(supplied) and supplied.isascii() and hmac.compare_digest(supplied, self.token)


class _Handler(BaseHTTPRequestHandler):
    timeout = 5
    protocol_version = "HTTP/1.1"
    server_version = "InterviewCopilotCompanion/1"
    sys_version = ""

    def log_message(self, *args):
        # 不记录配对令牌、请求正文或来源地址。
        return

    @property
    def companion(self):
        return self.server.companion

    def _send(self, code, body, content_type="text/plain; charset=utf-8", extra=None):
        data = body.encode("utf-8") if isinstance(body, str) else body
        self.send_response(code)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header("X-Frame-Options", "DENY")
        self.send_header("Content-Security-Policy",
                         "default-src 'none'; script-src 'unsafe-inline' blob:; style-src 'unsafe-inline'; "
                         "img-src 'self' data: blob:; connect-src 'self'; worker-src blob:; base-uri 'none'; form-action 'none'")
        for key, value in (extra or {}).items():
            self.send_header(key, value)
        self.end_headers()
        self.wfile.write(data)

    def _json(self, code, value):
        self._send(code, json.dumps(value, ensure_ascii=False), "application/json; charset=utf-8")

    def _query_token(self):
        query = parse_qs(urlsplit(self.path).query)
        return (query.get("token") or [""])[0]

    def _read_body(self, limit):
        try:
            length = int(self.headers.get("Content-Length", "0"))
        except ValueError:
            length = -1
        if length < 0 or length > limit or self.headers.get("Transfer-Encoding"):
            self.close_connection=True
            return None
        body=self.rfile.read(length)
        return body if len(body)==length else None

    def _discard_body(self, limit):
        """读取并丢弃可接受大小的请求正文，确保客户端能收到 403/404 响应。"""
        try:
            length = int(self.headers.get("Content-Length", "0"))
        except ValueError:
            length = -1
        if length < 0 or length > limit or self.headers.get("Transfer-Encoding"):
            self.close_connection = True
            return
        remaining = length
        while remaining > 0:
            chunk = self.rfile.read(min(65536, remaining))
            if not chunk:
                self.close_connection = True
                return
            remaining -= len(chunk)

    def do_GET(self):
        if getattr(self.companion, "_stopped", False):
            self.close_connection = True
            self._send(404, "Not Found")
            return
        route = urlsplit(self.path).path
        if route.startswith("/s/"):
            supplied = route[3:].strip("/")
            if not self.companion._authorized(supplied):
                self._send(404, "Not Found")
                return
            self._send(200, HTML_PAGE.replace("__TOKEN__", json.dumps(self.companion.token)),
                       "text/html; charset=utf-8")
            return
        if route == "/api/state":
            if not self.companion._authorized(self._query_token()):
                self._send(404, "Not Found")
                return
            self.companion.touch()
            self._json(200, self.companion.snapshot())
            return
        self._send(404, "Not Found")

    def do_POST(self):
        if getattr(self.companion, "_stopped", False):
            self._discard_body(MAX_DRAIN)
            self.close_connection = True
            self._send(404, "Not Found")
            return
        route = urlsplit(self.path).path
        # Windows 上关闭带未读正文的套接字可能让客户端收不到拒绝响应。
        # 限制丢弃的字节数，超限时不允许复用连接。
        if not self.companion._authorized(self._query_token()):
            self._discard_body(MAX_DRAIN)
            self._send(404, "Not Found")
            return
        if not self.companion.secure:
            self._discard_body(MAX_DRAIN)
            self._json(403, {"ok": False, "error": "HTTP 仅支持查看。远程操作和手机收音需要 HTTPS。"})
            return
        self.companion.touch()
        if route=="/api/audio":
            receiver=self.companion.receiver
            if not receiver or self.headers.get("X-Audio-Ticket")!=receiver.ticket:
                self._discard_body(MAX_DRAIN)
                self._json(403,{"ok":False})
                return
            body=self._read_body(192000)
            try:
                ok=body is not None and self.headers.get("Content-Type")=="application/octet-stream" and receiver.push(
                    self.headers.get("X-Audio-Ticket"),self.headers.get("X-Source"),
                    int(self.headers.get("X-Sequence","")),int(self.headers.get("X-Rate","")),
                    body,self.headers.get("X-End")=="1")
            except (TypeError,ValueError):
                ok=False
            self._json(202 if ok else 409,{"ok":ok})
            return
        if route=="/api/ack":
            body=self._read_body(512)
            ok_result=True
            reason=""
            try:
                raw=(body or b"").strip()
                if raw.startswith(b"{"):
                    data=json.loads(raw.decode("utf-8"))
                    if not isinstance(data,dict):
                        raise ValueError
                    number=int(data.get("number",-1))
                    ok_result=bool(data.get("ok",True))
                    reason=str(data.get("reason",""))[:80]
                else:
                    number=int(raw)
            except (ValueError,TypeError,UnicodeDecodeError):
                number=-1
            accepted=self.companion.acknowledge(number,ok=ok_result,reason=reason)
            self._json(200 if accepted else 409,{
                "ok":accepted,
                "executed":bool(accepted and ok_result),
                "ack":self.companion.command_ack,
                "blocked":deepcopy(self.companion.command_blocked) if accepted and not ok_result else None,
            })
            return
        if not self.companion.allow_remote:
            self._discard_body(MAX_DRAIN)
            self._json(403, {"ok": False, "error": "电脑端已关闭远程操作"})
            return
        if route=="/api/navigate":
            action=self._read_body(16)
            if action not in (b"prev",b"next",b"hold",b"local"):
                self._json(400,{"ok":False})
                return
            ok=self.companion.emit("navigate",action.decode("ascii"))
            self._json(202 if ok else 429,{"ok":ok})
            return
        if route == "/api/capture":
            if self._read_body(0) is None:
                self._send(400,"Bad Request")
                return
            ok = self.companion.emit("capture")
            self._json(202 if ok else 429, {"ok": ok})
            return
        if route == "/api/ask":
            try:
                declared = int(self.headers.get("Content-Length", "0"))
            except ValueError:
                declared = -1
            if declared > MAX_ASK * 4 or declared < 0 or self.headers.get("Transfer-Encoding"):
                self._discard_body(MAX_DRAIN)
                self._json(413, {"ok": False, "error": "题目过长"})
                return
            body = self._read_body(MAX_ASK * 4)
            if body is None:
                self._json(400, {"ok": False, "error": "请求不完整"})
                return
            try:
                text = body.decode("utf-8").strip()
            except UnicodeDecodeError:
                text = ""
            if not text or len(text) > MAX_ASK:
                self._json(400, {"ok": False, "error": "题目为空或过长"})
                return
            ok = self.companion.emit("ask", text)
            self._json(202 if ok else 429, {"ok": ok})
            return
        if route == "/api/upload":
            content_type = (self.headers.get("Content-Type") or "").split(";")[0].strip().lower()
            if content_type not in ("image/png", "image/jpeg", "image/webp", "image/bmp",
                                    "image/gif", "application/octet-stream"):
                self._discard_body(MAX_DRAIN)
                self._json(415, {"ok": False, "error": "仅支持图片"})
                return
            try:
                declared = int(self.headers.get("Content-Length", "0"))
            except ValueError:
                declared = -1
            if declared > MAX_UPLOAD or declared < 0 or self.headers.get("Transfer-Encoding"):
                self._discard_body(MAX_DRAIN)
                self._json(413, {"ok": False, "error": "图片为空或超过 8 MB"})
                return
            body = self._read_body(MAX_UPLOAD)
            if body is None or not body:
                self._json(413, {"ok": False, "error": "图片为空或超过 8 MB"})
                return
            ok = self.companion.emit("upload", body, content_type)
            self._json(202 if ok else 429, {"ok": ok})
            return
        self._send(404, "Not Found")


HTML_PAGE = r"""<!doctype html>
<html lang="zh-CN"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1,viewport-fit=cover">
<meta name="theme-color" content="#0f1118">
<link rel="icon" href="data:,">
<title>Interview Copilot · 双机位</title>
<style>
:root{color-scheme:dark;--bg:#0f1118;--card:#191d2b;--line:#2a3045;--ink:#eef1ff;--muted:#969fbd;--accent:#8f93ff;--good:#43d6b2;--warn:#ffb86b}
*{box-sizing:border-box}body{margin:0;background:radial-gradient(900px 420px at 100% -10%,#2a2c61 0,transparent 62%),var(--bg);color:var(--ink);font-family:"Microsoft YaHei UI","PingFang SC",system-ui,sans-serif;line-height:1.55;padding:0 13px 28px;max-width:760px;margin-inline:auto;min-height:100vh}
header{display:flex;align-items:center;justify-content:space-between;padding:20px 2px 8px;gap:10px}.kicker{font:600 10px/1.2 system-ui;letter-spacing:.18em;color:var(--accent)}h1{font-size:23px;margin:4px 0 0;line-height:1.25}.dot{font-size:12px;color:var(--muted);border:1px solid var(--line);padding:5px 9px;border-radius:99px;white-space:nowrap}.dot.ok{color:var(--good);border-color:#245b50}.card{background:rgba(25,29,43,.92);border:1px solid var(--line);border-radius:16px;padding:15px;margin:11px 0;box-shadow:0 12px 30px rgba(0,0,0,.14)}
.label{font-size:11px;letter-spacing:.12em;color:var(--muted);font-weight:700;margin-bottom:7px}.q{font-size:15px;line-height:1.7;white-space:pre-wrap;word-break:break-word;max-height:36vh;overflow:auto}.answer{font-size:18px;line-height:1.8;white-space:pre-wrap;word-break:break-word;overflow-wrap:anywhere}.muted,.hint{color:var(--muted);font-size:12px;line-height:1.65}.hint{margin:10px 0 2px}.meta{font-size:11px;color:var(--muted);margin-top:8px}.row{display:flex;align-items:center;justify-content:space-between;gap:10px}.mini{font-size:12px;color:var(--warn)}.actions{display:flex;gap:8px;flex-wrap:wrap;margin-top:12px}
button,.btn{appearance:none;border:1px solid #343b56;background:#232941;color:var(--ink);border-radius:10px;padding:10px 13px;font:600 14px/1.2 inherit;cursor:pointer;min-height:42px;display:inline-flex;align-items:center;justify-content:center}.btn{background:#2a3150}button:active,.btn:active{transform:translateY(1px)}button.primary{background:linear-gradient(135deg,#6e70ef,#4d53c7);border-color:#7779ef;color:#fff}button.ghost{background:transparent}button:disabled{opacity:.45;cursor:not-allowed}button.on{background:#1b4a41;border-color:#2d7969;color:#baf8ea}
details summary{cursor:pointer;font-weight:700;color:#c9ceff;list-style:none;display:flex;justify-content:space-between}details summary::after{content:"展开";font-size:12px;color:var(--muted);font-weight:400}details[open] summary::after{content:"收起"}details .answer{font-size:16px;margin-top:12px;max-height:55vh;overflow:auto}.askrow{display:flex;gap:8px;margin-top:10px}.askrow input{flex:1;min-width:0;background:#111521;border:1px solid #343b56;color:var(--ink);border-radius:10px;padding:10px 11px;font:15px/1.3 inherit;outline:none}.askrow input:focus{border-color:var(--accent)}footer{text-align:center;color:#7e87a4;font-size:11px;padding:14px 6px 0}.expired{color:var(--warn)!important}
</style></head><body>
<header><div><div class="kicker">INTERVIEW COPILOT</div><h1>双机位伴读</h1></div><span class="dot" id="dot">连接中…</span></header>

<section class="card">
<div class="row"><strong id="position">等待题目</strong><span class="mini" id="route"></span></div>
<div class="actions"><button disabled data-nav="prev">上一题</button><button disabled data-nav="next">下一题</button><button disabled data-nav="hold">固定 / 解除</button><button disabled data-nav="local">本地回答</button></div>
<div class="hint" id="navStatus" role="status"></div>
</section>
<section class="card">
<div class="row"><strong id="micRole">手机收音</strong><span id="micState" class="mini" role="status">未授权</span></div>
<div class="actions"><button id="mic" class="primary" disabled>开始实时收音</button><label class="btn">录制或选取短语音<input hidden id="clip" type="file" accept="audio/*" capture="user" disabled></label></div>
<div class="hint" id="micHint"></div><div class="q" id="heard"></div>
</section>
<section class="card"><div class="row"><div><div class="label" style="margin:0">语音播报</div><div class="hint" style="margin-top:4px">点一下开启后，简答完成后会自动朗读。请连接耳机。</div></div><button id="voice" class="primary">开启语音播报</button></div></section>

<section class="card"><div class="label">题目</div><div id="question" class="q muted">等待电脑端题目…</div><div id="origin" class="meta"></div></section>

<section class="card"><div class="row"><div class="label" style="margin:0">简答 / 核心思路</div><span id="busy" class="mini"></span></div><div id="answer" class="answer muted" style="margin-top:8px">等待答案…</div><div class="actions"><button id="read" class="primary">朗读当前答案</button><button id="stop" class="ghost">停止朗读</button></div></section>

<details class="card"><summary>完整回答</summary><div id="detail" class="answer muted">暂无</div></details>
<details class="card"><summary>延伸 / 补充</summary><div id="more" class="answer muted">暂无</div></details>

<section class="card"><div class="label">远程截图解题</div><div class="actions" style="margin-top:0"><button disabled id="capture">让电脑截图</button><label class="btn">拍照 / 选图<input disabled id="photo" type="file" accept="image/*" capture="environment" hidden></label></div><div class="hint" id="captureHint">图片在电脑端识别。API 模式下，题目文字和相关资料可能发给服务商。</div><div class="askrow"><input disabled id="askInput" maxlength="1800" placeholder="输入或粘贴一道题"><button disabled id="ask" class="primary">解题</button></div></section>

<footer>仅当前局域网与随机令牌可访问 · 电脑端停止双机位后本页立即失效</footer>
<script>
(() => {
  const TOKEN = __TOKEN__;
  const $ = id => document.getElementById(id);
  const synth = window.speechSynthesis || null;
  let unlocked = false, autoSpeak = false, lastAutoKey = "", lastState = null, pollTimer = 0, busyTimer = 0;
  let zhVoice = null;
  function chooseVoice(){
    if(!synth) return;
    const list = synth.getVoices() || [];
    zhVoice = list.find(v => v.localService && /^zh([-_]|$)/i.test(v.lang || "")) || null;
  }
  if(synth){ chooseVoice(); if(synth.onvoiceschanged !== undefined) synth.onvoiceschanged = chooseVoice; }
  function clean(text, short){
    let lines = String(text || "").replace(/\r/g,"").split("\n");
    if(short){ const first = (lines.find(x => x.trim()) || "").trim(); if(first.length < 80 && /[·、|]/.test(first)){ let gone=false; lines = lines.filter(x => { if(!gone && x.trim()===first){ gone=true; return false; } return true; }); } }
    return lines.map(x => x.trim()).filter(x => !x.startsWith("```") && x !== "—— 补充 ——").map(x => x.replace(/^#{1,6}\s*/,"").replace(/^\s*(?:[-*•]|\d+[.)、])\s+/,"").replace(/\*\*|__|`/g,"")).join("\n").trim();
  }
  function speak(text, force){
    if(!text) return;
    if(!synth){ $("read").textContent = "浏览器不支持朗读"; return; }
    if(!force && (!autoSpeak || !unlocked)) return;
    if(!unlocked) return;
    try{
      synth.cancel();
      const u = new SpeechSynthesisUtterance(text);
      u.lang = "zh-CN"; u.rate = 1.05; u.pitch = 1;
      if(!zhVoice){ $("read").textContent = "未发现本地中文音色"; return; }
       u.voice = zhVoice;
      synth.speak(u);
    }catch(e){}
  }
  $("voice").addEventListener("click", () => {
    if(!synth){ $("voice").textContent = "不支持朗读"; return; }
    unlocked = true; autoSpeak = true; lastAutoKey = "";
    $("voice").textContent = "语音播报已开启"; $("voice").classList.add("on");
    try{ synth.cancel(); }catch(e){}
    if(lastState && !lastState.busy && lastState.speech){ speak(lastState.speech, false); lastAutoKey = lastState.speech_key || lastState.speech; }
  });
  $("read").addEventListener("click", () => {
    if(!lastState) return;
    const text = lastState.answer || lastState.detail || lastState.question;
    if(!unlocked){ $("voice").click(); }
    speak(clean(text, !lastState.answer), true);
  });
  $("stop").addEventListener("click", () => { autoSpeak=false; if(synth) synth.cancel(); $("voice").textContent="开启语音播报"; $("voice").classList.remove("on"); });
  function clearPrivate(){ if(synth) synth.cancel(); lastState=null; for(const id of ["question","answer","detail","more","origin","heard","position","route"]) $(id).textContent=""; }
   function expired(){ disconnectAudio(); clearPrivate(); $("dot").textContent = "配对已失效"; $("dot").classList.remove("ok"); $("dot").classList.add("expired"); clearTimeout(pollTimer); }
  async function api(path, options){
    const joiner = path.includes("?") ? "&" : "?";
    const response = await fetch(path + joiner + "token=" + encodeURIComponent(TOKEN), Object.assign({cache:"no-store"}, options||{}));
    if(response.status === 404){ expired(); throw new Error("expired"); }
    return response;
  }
  function setText(id, text, placeholder){
    const el = $(id); const value = (text || "").trim(); el.textContent = value || placeholder || ""; el.classList.toggle("muted", !value);
  }
  let currentAudio=null, lastPoll=0, wakeLock=null, wakeGeneration=0;
  let handledCommand=0, receipts=[], sendingReceipts=false;
  const liveAvailable=!!(window.isSecureContext && navigator.mediaDevices && navigator.mediaDevices.getUserMedia);
  async function acquireWakeLock(){
    if(wakeLock || document.visibilityState!=="visible" || !("wakeLock" in navigator)) return;
    const generation=++wakeGeneration;
    try{
      const lock=await navigator.wakeLock.request("screen");
      if(generation!==wakeGeneration || !currentAudio || !currentAudio.stream || document.visibilityState!=="visible"){
        try{ lock.release().catch(()=>{}); }catch(e){}
        return;
      }
      wakeLock=lock;
      lock.addEventListener("release",()=>{ if(wakeLock===lock) wakeLock=null; });
    }catch(e){}
  }
  function releaseWakeLock(){
    wakeGeneration++;
    const lock=wakeLock; wakeLock=null;
    if(lock){ try{ lock.release().catch(()=>{}); }catch(e){} }
  }
  function audioEnded(a,msg){
    if(!a || currentAudio!==a) return;
    currentAudio=null;
    releaseWakeLock();
    if(a.stream) a.stream.getTracks().forEach(t=>t.stop());
    if(a.node) a.node.disconnect();
    if(a.ctx) a.ctx.close().catch(()=>{});
    $("mic").textContent="开始实时收音"; $("micState").textContent=msg;
  }
  function audioProgress(a){
    if(currentAudio!==a) return;
    if(a.clip) $("micState").textContent="发送中 · "+Math.min(100,Math.round(a.sentSamples/Math.max(1,a.total)*100))+"%";
    else $("micState").textContent="正在收音 · "+(a.sentSamples/Math.max(1,a.rate)).toFixed(1)+" 秒";
  }
  async function sendPCM(a,samples,end){
    if(currentAudio!==a) return;
    const pcm=new Int16Array(samples.length);
    for(let i=0;i<pcm.length;i++) pcm[i]=Math.max(-32768,Math.min(32767,Math.round(samples[i]*32768)));
    let response=null, failure=null;
    for(let attempt=0;attempt<3;attempt++){
      if(currentAudio!==a) return;
      try{
        response=await api("/api/audio",{method:"POST",headers:{"Content-Type":"application/octet-stream",
          "X-Audio-Ticket":a.ticket,"X-Source":a.id,"X-Sequence":String(a.seq),"X-Rate":String(a.rate),"X-End":end?"1":"0"},body:pcm});
      }catch(e){
        if(String(e.message)==="expired") throw e;
        failure=e;
      }
      if(response){
        if(response.ok){ a.seq++; a.sentSamples+=samples.length; return; }
        if(response.status!==429 && response.status<500) throw Error("audio-"+response.status);
        failure=Error("audio-"+response.status);
      }
      if(attempt<2) await new Promise(resolve=>setTimeout(resolve,180*(attempt+1)));
    }
    throw failure || Error("audio");
  }
  async function stopLive(a){
    if(!a || a.stopping) return;
    a.stopping=true;
    if(a.stream) a.stream.getTracks().forEach(t=>t.stop());
    try{
      if(a.node?.port){
        await new Promise(resolve=>{a.flushed=resolve;a.node.port.postMessage("flush");setTimeout(resolve,300);});
        a.flushed=null;
      }
      await a.pending;
      if(a.seq) await sendPCM(a,[],true);
      audioEnded(a,"已停止");
    }catch(e){audioEnded(a,"连接中断");}
  }
  function prepare(){
    if(location.protocol!=="https:" || currentAudio || !lastState || !lastState.audio_ticket) return;
    if(!confirm("请确认所有参与者同意采集。语音发往配对电脑进行本地转写，文字将存入本机记录。当前模式："+lastState.route+"。"+"继续吗？"))return;
    if(synth) synth.cancel();
    const a={ticket:lastState.audio_ticket,seq:0,id:Array.from(crypto.getRandomValues(new Uint32Array(3))).join("-"),pending:Promise.resolve(),count:0,sentSamples:0,lastLabel:0};
    currentAudio=a;
    $("micState").textContent="准备中";
    return a;
  }
  $("mic").onclick=async()=>{
    if(currentAudio){await stopLive(currentAudio);return;}
    const a=prepare(); if(!a)return;
    try{
      a.clip=false;
      a.ctx=new (window.AudioContext||window.webkitAudioContext)();
      await a.ctx.resume();
      if(a!==currentAudio)return;
      const stream=await navigator.mediaDevices.getUserMedia({audio:{channelCount:1,echoCancellation:true,noiseSuppression:true,autoGainControl:true},video:false});
      if(a!==currentAudio){stream.getTracks().forEach(t=>t.stop());return;}
      a.stream=stream; a.rate=a.ctx.sampleRate;
      a.ctx.onstatechange=()=>{if(currentAudio===a && !a.stopping && a.ctx.state==="suspended")a.ctx.resume().catch(()=>{});};
      const input=a.ctx.createMediaStreamSource(stream);
      const onData=data=>{
        if(currentAudio!==a || (a.stopping && !a.flushed))return;
        if(++a.count>24){audioEnded(a,"网络积压，已停收");return;}
        a.pending=a.pending.then(()=>sendPCM(a,data,false)).then(()=>{
          a.count--;
          const now=performance.now();
          if(now-(a.lastLabel||0)>450){a.lastLabel=now;audioProgress(a);}
        }).catch(()=>audioEnded(a,"发送失败，已停收"));
      };
      if(a.ctx.audioWorklet){
        const src="class Tap extends AudioWorkletProcessor{constructor(){super();this.data=new Float32Array(4096);this.i=0;this.port.onmessage=()=>{this.port.postMessage(this.data.slice(0,this.i));this.i=0;this.port.postMessage(null);};}process(inputs){const ch=inputs[0][0];if(ch)for(const sample of ch){this.data[this.i++]=sample;if(this.i===this.data.length){this.port.postMessage(this.data);this.i=0;}}return true;}}registerProcessor('tap',Tap);";
        const url=URL.createObjectURL(new Blob([src],{type:"text/javascript"}));
        try{await a.ctx.audioWorklet.addModule(url);}catch(e){}finally{URL.revokeObjectURL(url);}
        if(a!==currentAudio)return;
        try{a.node=new AudioWorkletNode(a.ctx,"tap");a.node.port.onmessage=e=>{if(e.data===null){a.flushed?.();return;}if(e.data.length)onData(e.data);};}catch(e){}
      }
      if(!a.node){
        a.node=a.ctx.createScriptProcessor(4096,1,1);
        a.node.onaudioprocess=e=>onData(e.inputBuffer.getChannelData(0).slice());
      }
      input.connect(a.node);a.node.connect(a.ctx.destination);
      stream.getAudioTracks()[0].onended=()=>stopLive(a);
      acquireWakeLock();
      $("mic").textContent="停止收音"; $("micState").textContent="正在收音 · 0.0 秒";
    }catch(e){audioEnded(a,"无法开启，请检查权限或改用短语音");}
  };
  $("clip").onchange=async()=>{
    const file=$("clip").files[0]; $("clip").value="";
    if(!file || currentAudio)return;
    if(file.size>4*1024*1024){$("micState").textContent="文件需小于 4 MB";return;}
    const a=prepare(); if(!a)return;
    try{
      a.clip=true;
      a.ctx=new (window.AudioContext||window.webkitAudioContext)({sampleRate:16000});
      const buffer=await a.ctx.decodeAudioData(await file.arrayBuffer());
      if(currentAudio!==a)return;
      if(buffer.duration>30 || !buffer.length)throw Error("duration");
      a.rate=buffer.sampleRate;
      const data=buffer.getChannelData(0);
      a.total=data.length; a.lastLabel=0;
      for(let i=0;i<data.length && currentAudio===a;i+=a.rate){
        audioProgress(a);
        await sendPCM(a,data.subarray(i,i+a.rate),i+a.rate>=data.length);
        audioProgress(a);
        if(i+1<data.length) await new Promise(resolve=>setTimeout(resolve,120));
      }
      audioEnded(a,"已发送");
    }catch(e){audioEnded(a,"请用 30 秒内的可解码音频，检查电脑授权");}
  };
  const disconnectAudio=()=>audioEnded(currentAudio,"已停止");
  window.addEventListener("pagehide",disconnectAudio);
  document.addEventListener("visibilitychange",()=>{
    if(document.hidden && currentAudio?.stream)disconnectAudio();
    else if(!document.hidden && currentAudio?.stream)acquireWakeLock();
  });
  setInterval(()=>{if(currentAudio && Date.now()-lastPoll>4500)disconnectAudio();},500);
  function pruneReceipts(state){
    const ack=Number(state.command_ack||0);
    if(ack>0) receipts=receipts.filter(item=>item.no>ack);
  }
  async function flushReceipts(){
    if(sendingReceipts) return;
    sendingReceipts=true;
    try{
      while(receipts.length){
        const item=receipts[0];
        let response;
        try{
          response=await api("/api/ack",{method:"POST",headers:{"Content-Type":"application/json;charset=utf-8"},
            body:JSON.stringify({number:item.no,ok:item.ok,reason:item.reason})});
        }catch(e){
          if(String(e.message)==="expired") receipts=[];
          break;
        }
        if(!response.ok){ if(response.status===404) receipts=[]; break; }
        receipts.shift();
      }
    }finally{ sendingReceipts=false; }
  }
  function enqueueReceipt(number, ok, reason){
    receipts.push({no:number,ok:!!ok,reason:reason||""});
    flushReceipts();
  }
  function executeCommands(state){
    const list=Array.isArray(state.commands)?state.commands:[];
    for(const entry of list){
      if(!Array.isArray(entry) || entry.length<2) continue;
      const number=Number(entry[0]), command=String(entry[1]);
      if(!Number.isFinite(number) || number<=handledCommand) continue;
      let ok=true, reason="", title="";
      if(command==="top"){ window.scrollTo(0,0); title="回顶部"; }
      else if(command==="up" || command==="down"){
        window.scrollBy(0,(command==="up"?-1:1)*innerHeight*.7);
        title=command==="up"?"上翻":"下翻";
      }else if(command==="read"){
        title="朗读";
        if(currentAudio){ ok=false; reason="正在收音，未执行朗读"; }
        else if(!synth){ ok=false; reason="浏览器不支持朗读"; }
        else if(!unlocked){ ok=false; reason="请先开启语音播报"; }
        else if(!zhVoice){ ok=false; reason="未发现本地中文音色"; }
        else if(!state.speech){ ok=false; reason="当前没有可朗读的简答"; }
        else speak(state.speech,true);
      }else if(command==="stop"){ $("stop").click(); title="停止朗读"; }
      else { ok=false; reason="未知指令"; }
      handledCommand=number;
      $("navStatus").textContent=ok?("电脑端指令："+title):("电脑端指令未执行："+reason);
      enqueueReceipt(number,ok,reason);
    }
  }
  for(const btn of document.querySelectorAll("[data-nav]"))btn.onclick=async()=>{
    try{
      const res=await api("/api/navigate",{method:"POST",body:btn.dataset.nav});
      $("navStatus").textContent=res.ok?"操作已送达":"电脑端未允许";
    }catch(e){$("navStatus").textContent="连接中断";}
  };
  function render(state){
    lastPoll=Date.now();
    if(currentAudio && currentAudio.ticket!==state.audio_ticket)disconnectAudio();
    $("position").textContent=state.position;
    $("route").textContent=state.route;
    $("heard").textContent=state.heard;
    $("micRole").textContent="手机收音"+(state.audio_ticket?(state.audio_role==="mic"?" · 本人作答":" · 对方提问"):"");
    $("mic").disabled=!state.audio_ticket || !liveAvailable;
    $("clip").disabled=!state.audio_ticket || !!currentAudio;
    $("micHint").textContent=location.protocol!=="https:"?"HTTP 未加密，仅供查看。手机收音和远程操作需要 HTTPS。":!state.audio_ticket?"请先在电脑的双机位面板授权本场手机收音。":(liveAvailable?"保持页面在前台，离开页面会停止。":"实时收音需要受信任的 HTTPS。可录制短语音，系统可能保留录音。")+" 短语音限 30 秒、4 MB。";
    if(!state.audio_ticket)$("micState").textContent="未授权";
    else if($("micState").textContent==="未授权")$("micState").textContent="就绪";
    document.querySelectorAll("[data-nav]").forEach(b=>b.disabled=location.protocol!=="https:" || state.allow_remote!==true);
    pruneReceipts(state);
    executeCommands(state);
    if(receipts.length) flushReceipts();
    if(lastState && lastState.question!==state.question && synth)synth.cancel();
     lastState = state;
    $("dot").textContent = state.online ? "已连接电脑" : "电脑端待命";
    $("dot").classList.toggle("ok", !!state.online);
    setText("question", state.question, "等待电脑端题目…");
    setText("origin", state.origin || "");
    setText("answer", state.answer, "等待答案…");
    setText("detail", state.detail, "暂无");
    const more = [state.more, state.extra && ("补充\n" + state.extra)].filter(Boolean).join("\n\n");
    setText("more", more, "暂无");
    $("busy").textContent = state.busy ? "生成中…" : (state.done && state.answer ? "已完成" : "");
    const remote = location.protocol === "https:" && state.allow_remote === true;
    $("capture").disabled = !remote; $("photo").disabled = !remote; $("ask").disabled = !remote; $("askInput").disabled = !remote;
    $("captureHint").textContent = remote ? "图片在电脑端识别。API 模式下，题目文字和相关资料可能发给服务商。" : "电脑端已关闭远程操作，仍可查看与朗读本页答案。";
    if(!currentAudio && state.speech && !state.busy && state.done && autoSpeak && unlocked){
      const key = state.speech_key || (state.question + "|" + state.speech);
      if(key !== lastAutoKey){ lastAutoKey = key; speak(state.speech, false); }
    }
  }
  async function poll(){
    clearTimeout(pollTimer);
    try{
      const response = await api("/api/state");
      if(response.ok) render(await response.json());
    }catch(e){
      disconnectAudio(); clearPrivate(); if(String(e.message) !== "expired"){ $("dot").textContent = "连接中断，请确认电脑端仍在运行；已停止双机位时此页失效"; $("dot").classList.remove("ok"); }
    }
    if(!$("dot").classList.contains("expired")) pollTimer = setTimeout(poll, 380);
  }
  async function postAction(path, options, message){
    try{
      const response = await api(path, options);
      const data = await response.json();
      $("captureHint").textContent = data.ok ? message : (data.error || "电脑端忙，请稍后重试");
      if(data.ok) clearTimeout(busyTimer), busyTimer = setTimeout(() => { $("captureHint").textContent = "图片在电脑端识别。API 模式下，题目文字和相关资料可能发给服务商。"; }, 7000);
    }catch(e){ if(String(e.message) !== "expired") $("captureHint").textContent = "发送失败，请确认电脑端双机位仍在运行"; }
  }
  $("capture").addEventListener("click", () => {
    if(!confirm("让电脑端立即截取当前屏幕并解题？")) return;
    postAction("/api/capture", {method:"POST"}, "已发送截图指令，电脑端正在截取并识别屏幕…");
  });
  $("photo").addEventListener("change", () => {
    const file = $("photo").files && $("photo").files[0]; if(!file) return;
    if(file.size > 8 * 1024 * 1024){ $("captureHint").textContent = "图片超过 8 MB，请压缩或裁剪后再试"; $("photo").value = ""; return; }
    postAction("/api/upload", {method:"POST", headers:{"Content-Type": file.type || "application/octet-stream"}, body:file}, "图片已发送，电脑端正在本地识别…");
    $("photo").value = "";
  });
  $("ask").addEventListener("click", () => {
    const text = $("askInput").value.trim(); if(!text) return;
    postAction("/api/ask", {method:"POST", headers:{"Content-Type":"text/plain;charset=utf-8"}, body:text}, "题目已发送，电脑端正在解答…");
    $("askInput").value = "";
  });
  poll();
})();
</script></body></html>
"""
