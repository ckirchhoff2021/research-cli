"""AI Lab 统一 FastAPI 主网关。

单端口聚合不在 Media Lab 中的 5 大本地智能与科研学习工坊：
- /apps/local_ai         -> LocalMind (Apple Silicon 全栈本地 AI 工作台)
- /apps/knowledge        -> Knowledge Studio (私人知识库)
- /apps/voice_companion  -> EchoMate (全离线本地语音伙伴)
- /apps/math             -> Math Studio (曲线曲面工作室)
- /apps/english          -> English Studio (英语进阶工作室)
"""
from __future__ import annotations

import re
import time
from pathlib import Path

from dotenv import load_dotenv
from fastapi import FastAPI, Request
from fastapi.responses import FileResponse, RedirectResponse, Response
from fastapi.staticfiles import StaticFiles

load_dotenv()

from web.english_studio.backend.server import app as english_app
from web.knowledge_studio.backend.server import app as knowledge_app
from web.local_ai_hub.backend.server import app as local_ai_app
from web.math_studio.backend.server import app as math_app
from web.voice_companion.backend.server import app as voice_companion_app

STATIC_DIR = Path(__file__).resolve().parent / "static"

MOUNTED_STUDIOS = {
    "local_ai": local_ai_app,
    "knowledge": knowledge_app,
    "voice_companion": voice_companion_app,
    "math": math_app,
    "english": english_app,
}


def _build_prefix_shim(prefix: str) -> str:
    """注入到子工坊 HTML 中的路径前缀适配器 + pywebview Cmd+R 快捷键刷新支持。"""
    return f"""<script>
(function(){{
  var P = "{prefix}";
  window.__AILAB_PREFIX__ = P;
  function rw(u){{
    if (typeof u !== "string") return u;
    if (u.startsWith(P + "/")) return u;
    if (u.startsWith("/api/") || u.startsWith("/media/") || u.startsWith("/static/")) return P + u;
    return u;
  }}
  var origFetch = window.fetch;
  window.fetch = function(input, init){{
    if (typeof input === "string") return origFetch.call(this, rw(input), init);
    if (input && typeof input.url === "string") {{
      var nu = rw(input.url);
      if (nu !== input.url) return origFetch.call(this, new Request(nu, input), init);
    }}
    return origFetch.call(this, input, init);
  }};
  if (window.EventSource) {{
    var OrigES = window.EventSource;
    window.EventSource = function(url, cfg){{ return new OrigES(rw(url), cfg); }};
    window.EventSource.prototype = OrigES.prototype;
  }}
  var origOpen = window.open;
  window.open = function(url, target, features){{ return origOpen.call(this, rw(url), target, features); }};
  var origSetAttr = Element.prototype.setAttribute;
  Element.prototype.setAttribute = function(name, value){{
    if ((name === "src" || name === "href") && typeof value === "string") value = rw(value);
    return origSetAttr.call(this, name, value);
  }};
  function patchProp(proto, prop){{
    var d = Object.getOwnPropertyDescriptor(proto, prop);
    if (!d || !d.set) return;
    Object.defineProperty(proto, prop, {{
      get: d.get,
      set: function(v){{ return d.set.call(this, rw(v)); }},
      configurable: true,
      enumerable: true
    }});
  }}
  patchProp(HTMLImageElement.prototype, "src");
  patchProp(HTMLMediaElement.prototype, "src");
  patchProp(HTMLSourceElement.prototype, "src");
  patchProp(HTMLAnchorElement.prototype, "href");
  var innerDesc = Object.getOwnPropertyDescriptor(Element.prototype, "innerHTML");
  if (innerDesc && innerDesc.set) {{
    Object.defineProperty(Element.prototype, "innerHTML", {{
      get: innerDesc.get,
      set: function(html){{
        if (typeof html === "string" && (html.indexOf("/api/") !== -1 || html.indexOf("/media/") !== -1 || html.indexOf("/static/") !== -1)) {{
          html = html.replace(/(src|href)=(["'])\\/(api|media|static)\\//g, "$1=$2" + P + "/$3/");
        }}
        return innerDesc.set.call(this, html);
      }},
      configurable: true,
      enumerable: true
    }});
  }}
  window.addEventListener("keydown", function(e){{
    if ((e.metaKey || e.ctrlKey) && (e.key === "r" || e.key === "R")) {{
      e.preventDefault();
      window.location.href = P + "/?v=" + Date.now();
    }}
  }});
}})();
</script>"""


def _build_theme_override(studio_name: str) -> str:
    """统一子工坊在 AI Lab 内的深色主题配色。"""
    if studio_name == "knowledge":
        return """<script>
document.addEventListener("DOMContentLoaded", function(){
  if (!localStorage.getItem("ks_theme")) {
    document.body.setAttribute("data-theme", "dark");
  }
});
</script>"""
    return ""


def _rewrite_html_assets(html: str, prefix: str) -> str:
    """重写子工坊根路径静态资源并追加动态时间戳参数，彻底击穿 WKWebView 磁盘缓存。"""
    ver = str(int(time.time() * 1000))
    # 1. 重写 /static/... 或根路径 /(style.css|styles.css|app.js|data.js) -> /apps/<name>/...
    html = re.sub(
        r'(src|href)=(["\'])/(static/|style\.css|styles\.css|app\.js|data\.js)',
        rf'\1=\2{prefix}/\3',
        html,
    )

    # 2. 为所有本地 .css / .js 引用追加 ?v=<ver>，跳过外部 http(s):// 或 // CDN 链接
    def _bust(m: re.Match[str]) -> str:
        attr, quote, url = m.group(1), m.group(2), m.group(3)
        if url.startswith(("http://", "https://", "//", "data:")):
            return m.group(0)
        sep = "&" if "?" in url else "?"
        return f"{attr}={quote}{url}{sep}v={ver}{quote}"

    html = re.sub(r'(src|href)=(["\'])([^"\']+\.(?:css|js)(?:\?[^"\']*)?)\2', _bust, html)
    return html


app = FastAPI(title="AI Lab Unified Gateway", docs_url="/api/docs")


@app.middleware("http")
async def _gateway_middleware(request: Request, call_next):
    path = request.url.path

    for name in MOUNTED_STUDIOS:
        if path == f"/apps/{name}":
            return RedirectResponse(url=f"/apps/{name}/", status_code=307)

    resp = await call_next(request)

    ctype = resp.headers.get("content-type", "")
    if path.startswith("/apps/") and ("text/css" in ctype or "javascript" in ctype):
        headers = dict(resp.headers)
        headers["Cache-Control"] = "no-cache, no-store, must-revalidate"
        headers["Pragma"] = "no-cache"
        headers["Expires"] = "0"
        body = b""
        async for chunk in resp.body_iterator:
            body += chunk
        headers.pop("content-length", None)
        return Response(content=body, status_code=resp.status_code, headers=headers, media_type=ctype.split(";")[0])

    if path.startswith("/apps/") and "text/html" in ctype:
        parts = path.split("/")
        if len(parts) >= 3 and parts[2] in MOUNTED_STUDIOS:
            prefix = f"/apps/{parts[2]}"
            body = b""
            async for chunk in resp.body_iterator:
                body += chunk
            text = body.decode("utf-8", errors="replace")
            text = _rewrite_html_assets(text, prefix)
            shim = _build_prefix_shim(prefix) + "\n" + _build_theme_override(parts[2])
            if "<head>" in text:
                text = text.replace("<head>", "<head>\n" + shim, 1)
            else:
                text = shim + "\n" + text
            headers = dict(resp.headers)
            headers.pop("content-length", None)
            headers["Cache-Control"] = "no-cache, no-store, must-revalidate"
            headers["Pragma"] = "no-cache"
            headers["Expires"] = "0"
            return Response(content=text.encode("utf-8"), status_code=resp.status_code, headers=headers, media_type="text/html")

    return resp


@app.get("/api/health")
def health():
    return {"ok": True, "app": "ai_lab", "studios": list(MOUNTED_STUDIOS.keys())}


for name, subapp in MOUNTED_STUDIOS.items():
    app.mount(f"/apps/{name}", subapp)


@app.get("/")
def index():
    return FileResponse(
        STATIC_DIR / "index.html",
        headers={"Cache-Control": "no-cache, no-store, must-revalidate", "Pragma": "no-cache", "Expires": "0"},
    )


app.mount("/static", StaticFiles(directory=str(STATIC_DIR)), name="static")
