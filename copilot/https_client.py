"""应用内 HTTPS。补足新安装 Windows 尚未获取的公共 CA，保留系统和自定义 CA。"""
from functools import lru_cache
import ssl
from urllib.error import HTTPError
from urllib.request import urlopen

import certifi


@lru_cache(maxsize=1)
def trusted_context():
    ctx = ssl.create_default_context()
    ctx.load_verify_locations(cafile=certifi.where())
    ctx.set_alpn_protocols(["http/1.1"])
    return ctx


def open_asset(url, timeout):
    return urlopen(url, timeout=timeout, context=trusted_context())


def download_problem(exc):
    """只报告分类，不能把重定向签名、代理地址或私有路径显示在界面。"""
    err = getattr(exc, "reason", exc)
    if isinstance(err, ssl.SSLCertVerificationError):
        return "证书验证失败，请检查系统时间及代理证书"
    if isinstance(exc, HTTPError):
        return "下载服务返回 HTTP " + str(exc.code)
    if isinstance(err, TimeoutError):
        return "下载超时，可重试续传"
    if isinstance(err, PermissionError):
        return "目录不可写或文件被占用"
    if getattr(err, "errno", None) == 28:
        return "磁盘空间不足"
    return "请检查网络和磁盘空间"
