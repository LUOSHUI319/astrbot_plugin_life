# -*- coding: utf-8 -*-
"""网络层：一个带 cookie 的抓取器，全包共用。

踩过的坑都在这层一起解决：
- gzip：有些 CDN 不问就压，不解压就是二进制乱码
- Cookie：B站不带 buvid3 直接 412
- 证书：Windows 上证书链常不全，看资讯没必要中断
- 重试：单次超时不能拖死整轮
"""
import gzip
import http.cookiejar
import json
import ssl
import time
import urllib.request

UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/120.0 Safari/537.36")

CTX = ssl.create_default_context()
CTX.check_hostname = False
CTX.verify_mode = ssl.CERT_NONE


class Fetcher:
    """持有一个 cookie jar 的抓取器。同一个实例内 cookie 自动延续。"""

    def __init__(self):
        self.cj = http.cookiejar.CookieJar()
        self.opener = urllib.request.build_opener(
            urllib.request.HTTPCookieProcessor(self.cj),
            urllib.request.HTTPSHandler(context=CTX),
        )
        self._warmed = set()

    # ---------------------------------------------------------------- 基础
    def _open(self, url, timeout, referer, extra_headers):
        headers = {"User-Agent": UA}
        if referer:
            headers["Referer"] = referer
        if extra_headers:
            headers.update(extra_headers)
        req = urllib.request.Request(url, headers=headers)
        return self.opener.open(req, timeout=timeout)

    def get(self, url, referer=None, timeout=12, retries=2, headers=None):
        """取文本。自动解 gzip / deflate，失败重试。"""
        last = None
        for i in range(retries + 1):
            try:
                with self._open(url, timeout, referer, headers) as r:
                    raw = r.read()
                    enc = (r.headers.get("Content-Encoding") or "").lower()
                    if "gzip" in enc:
                        raw = gzip.decompress(raw)
                    elif "deflate" in enc:
                        import zlib
                        raw = zlib.decompress(raw, -zlib.MAX_WBITS)
                    return raw.decode("utf-8", "ignore")
            except Exception as e:
                last = e
                time.sleep(1.0 * (i + 1))
        raise last

    def get_json(self, url, referer=None, timeout=12, retries=2):
        text = self.get(url, referer=referer, timeout=timeout, retries=retries)
        return json.loads(text)

    # ---------------------------------------------------------------- Cookie 预热
    def warmup(self, url):
        """访问一次页面，只为让服务器种 cookie。B站搜索不做这步必 412。"""
        if url in self._warmed:
            return
        try:
            with self._open(url, 12, None, None):
                pass
        except Exception:
            pass
        self._warmed.add(url)

    @property
    def cookie_names(self):
        return sorted(c.name for c in self.cj)


# 全包共用的实例
fetcher = Fetcher()
