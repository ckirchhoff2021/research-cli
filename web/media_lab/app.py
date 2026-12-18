"""Media Lab 统一 FastAPI 主网关。

单端口聚合 6 大核心模块：
- /apps/image       -> Image Studio
- /apps/picturebook -> Picture Book Studio (新建)
- /apps/drama       -> Drama Studio
- /apps/podcast     -> Podcast Studio
- /apps/timeseries  -> TimesFM Studio (联动托管本地 servers/ timesfm3-mlx)
- 内置资产画廊 (/api/assets) 与可视化配置中心 (/api/config)
"""
from __future__ import annotations

import asyncio
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any

from dotenv import load_dotenv
from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import FileResponse, RedirectResponse, Response
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

load_dotenv()

from web.media_lab.core.assets import (
    list_assets,
    resolve_output_path,
    reveal_in_finder,
    send_asset_to_studio,
)
from web.media_lab.core.config import get_config_snapshot, update_env_values
from web.media_lab.core.ffmpeg_util import ensure_ffmpeg_in_path
from web.media_lab.core.service_manager import timesfm_manager

# 导入各工坊子应用与事件总线
from web.drama_studio.backend import jobs as drama_jobs
from web.drama_studio.backend.server import app as drama_app
from web.image_studio.backend import jobs as image_jobs
from web.image_studio.backend.server import app as image_app
from web.picturebook_studio.backend import jobs as picturebook_jobs
from web.picturebook_studio.backend.server import app as picturebook_app
from web.podcast_studio.backend import jobs as podcast_jobs
from web.podcast_studio.backend.server import app as podcast_app
from web.speech_studio.backend.server import app as speech_app
from web.speech_studio.backend.service_manager import stop_all_speech_services
from web.gallery3d_studio.server import app as gallery3d_app
from web.billiards_studio.server import app as billiards_app
from web.music_viz_studio.server import app as musicviz_app
from web.threejs_studio.backend.server import app as threejs_app
from web.timeseries_studio.backend.server import app as timeseries_app

STATIC_DIR = Path(__file__).resolve().parent / "static"

MOUNTED_STUDIOS = {
    "image": image_app,
    "picturebook": picturebook_app,
    "drama": drama_app,
    "podcast": podcast_app,
    "threejs": threejs_app,
    "musicviz": musicviz_app,
    "billiards": billiards_app,
    "gallery3d": gallery3d_app,
    "speech": speech_app,
    "timeseries": timeseries_app,
}

FFMPEG_INFO: dict[str, Any] = {}


def _build_prefix_shim(prefix: str) -> str:
    """注入到子工坊 HTML 中的极简路径前缀适配器，使原 /api/ 与 /media/ 自动映射到挂载前缀。"""
    return f"""<script>
(function(){{
  var P = "{prefix}";
  window.__MEDIALAB_PREFIX__ = P;
  function rw(u){{
    if (typeof u !== "string") return u;
    if (u.startsWith(P + "/")) return u;
    if (u.startsWith("/api/") || u.startsWith("/media/")) return P + u;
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
        if (typeof html === "string" && (html.indexOf("/api/") !== -1 || html.indexOf("/media/") !== -1)) {{
          html = html
            .replace(/(src|href)=(["'])\\/(api|media)\\//g, "$1=$2" + P + "/$3/");
        }}
        return innerDesc.set.call(this, html);
      }},
      configurable: true,
      enumerable: true
    }});
  }}
}})();
</script>"""


@asynccontextmanager
async def lifespan(_app: FastAPI):
    global FFMPEG_INFO
    FFMPEG_INFO = ensure_ffmpeg_in_path()
    loop = asyncio.get_running_loop()
    for bus in (image_jobs.bus, drama_jobs.bus, podcast_jobs.bus, picturebook_jobs.bus):
        bus.bind_loop(loop)
    try:
        yield
    finally:
        if timesfm_manager.status().get("managed"):
            timesfm_manager.stop()
        stop_all_speech_services()


app = FastAPI(title="Media Lab Unified Gateway", docs_url="/api/docs", lifespan=lifespan)


@app.middleware("http")
async def _gateway_middleware(request: Request, call_next):
    path = request.url.path

    # 1. /apps/<studio> 无尾斜杠时自动 307 重定向到 /apps/<studio>/，确保相对资源正确解析
    for name in MOUNTED_STUDIOS:
        if path == f"/apps/{name}":
            return RedirectResponse(url=f"/apps/{name}/", status_code=307)

    resp = await call_next(request)

    # 2. 对挂载子工坊返回的 HTML 自动注入前缀适配脚本
    ctype = resp.headers.get("content-type", "")
    if path.startswith("/apps/") and "text/html" in ctype:
        parts = path.split("/")
        if len(parts) >= 3 and parts[2] in MOUNTED_STUDIOS:
            prefix = f"/apps/{parts[2]}"
            body = b""
            async for chunk in resp.body_iterator:
                body += chunk
            text = body.decode("utf-8", errors="replace")
            shim = _build_prefix_shim(prefix)
            if "<head>" in text:
                text = text.replace("<head>", "<head>\n" + shim, 1)
            else:
                text = shim + "\n" + text
            headers = dict(resp.headers)
            headers.pop("content-length", None)
            headers["Cache-Control"] = "no-cache, must-revalidate"
            return Response(content=text.encode("utf-8"), status_code=resp.status_code, headers=headers, media_type="text/html")

    if path == "/" or path.endswith((".html", ".js", ".css")):
        resp.headers["Cache-Control"] = "no-cache, must-revalidate"
    return resp


# ── 系统健康与全局状态 ───────────────────────────────────────
@app.get("/api/health")
def health():
    return {
        "ok": True,
        "ffmpeg": FFMPEG_INFO,
        "studios": list(MOUNTED_STUDIOS.keys()),
        "timesfm": timesfm_manager.status(),
    }


@app.post("/api/shutdown")
async def api_shutdown():
    """从界面一键彻底关闭 Media Lab 主网关与托管的 TimesFM 子进程。"""
    import os
    import threading

    def _exit_later() -> None:
        import time

        time.sleep(0.35)
        try:
            timesfm_manager.stop()
        except Exception:
            pass
        try:
            stop_all_speech_services()
        except Exception:
            pass
        os._exit(0)

    threading.Thread(target=_exit_later, daemon=True).start()
    return {"ok": True, "message": "正在关闭 Media Lab 并回收全部后台资源…"}


# ── 配置中心 (.env) ─────────────────────────────────────────
@app.get("/api/config")
def api_get_config():
    return {"ok": True, "config": get_config_snapshot(), "ffmpeg": FFMPEG_INFO}


class ConfigUpdateBody(BaseModel):
    updates: dict[str, str]


@app.post("/api/config")
def api_update_config(body: ConfigUpdateBody):
    return {"ok": True, **update_env_values(body.updates)}


# ── TimesFM 本地推理服务托管 ─────────────────────────────────
@app.get("/api/services/timesfm/status")
def api_timesfm_status():
    return {"ok": True, **timesfm_manager.status()}


class TimesFMStartBody(BaseModel):
    model: str | None = None


@app.post("/api/services/timesfm/start")
def api_timesfm_start(body: TimesFMStartBody):
    try:
        return {"ok": True, **timesfm_manager.start(body.model)}
    except ValueError as e:
        raise HTTPException(400, str(e)) from e


@app.post("/api/services/timesfm/stop")
def api_timesfm_stop():
    return {"ok": True, **timesfm_manager.stop()}


# ── 统一资产中心 (Asset Hub) ─────────────────────────────────
@app.get("/api/assets")
def api_list_assets(category: str = "all", folder: str = "all", q: str = "", limit: int = 120):
    return {"ok": True, **list_assets(category=category, folder=folder, query=q, limit=limit)}


@app.get("/api/assets/file/{rel_path:path}")
def api_get_asset_file(rel_path: str):
    try:
        target = resolve_output_path(rel_path)
    except ValueError as e:
        raise HTTPException(400, str(e)) from e
    except FileNotFoundError as e:
        raise HTTPException(404, str(e)) from e
    return FileResponse(target)


class SendAssetBody(BaseModel):
    rel_path: str
    target_studio: str


@app.post("/api/assets/send")
def api_send_asset(body: SendAssetBody):
    try:
        return send_asset_to_studio(body.rel_path, body.target_studio)
    except (ValueError, FileNotFoundError) as e:
        raise HTTPException(400, str(e)) from e


class RevealBody(BaseModel):
    rel_path: str


@app.post("/api/assets/reveal")
def api_reveal_asset(body: RevealBody):
    try:
        return reveal_in_finder(body.rel_path)
    except (ValueError, FileNotFoundError) as e:
        raise HTTPException(400, str(e)) from e


# ── 挂载 5 个业务工坊子应用 ──────────────────────────────────
for _name, _subapp in MOUNTED_STUDIOS.items():
    app.mount(f"/apps/{_name}", _subapp, name=f"studio_{_name}")

# ── 主工作台静态壳界面 ───────────────────────────────────────
app.mount("/", StaticFiles(directory=str(STATIC_DIR), html=True), name="shell_static")
