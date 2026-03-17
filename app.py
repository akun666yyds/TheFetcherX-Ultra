# app.py
from __future__ import annotations
import io, re, json, time, base64, traceback, asyncio
from typing import List, Optional, Any, Dict
import inspect
from fastapi import FastAPI, Request, UploadFile, File, Form
from fastapi.responses import HTMLResponse, JSONResponse
from fastapi.templating import Jinja2Templates
from fastapi.staticfiles import StaticFiles
from googletrans import Translator, constants

from rag import rag_search
from websearch import fetch_snippets
from fuse import compare, build_prompt, pack_sources
from external_api import ask as llm_ask
from config import settings
import pytesseract
from PIL import Image
from pdf2image import convert_from_bytes
import os
import PyPDF2
import docx

#工具函数（仅多模态相关增强）
async def _maybe_call(func, *args, **kwargs):
    """
    既兼容同步函数，也兼容 async 协程函数。
    """
    res = func(*args, **kwargs)
    return await res if inspect.isawaitable(res) else res

def _safe_text(data: bytes, name: str) -> str:
    try:
        return data.decode("utf-8", "ignore")[:6000]
    except Exception:
        return f"[binary:{name}]"

def _is_image(name: str) -> bool:
    name = (name or "").lower()
    return name.endswith((".png", ".jpg", ".jpeg", ".webp", ".bmp", ".gif", ".tiff"))

def _img_to_base64_png(data: bytes) -> str:
    # 把任意图片转为 PNG base64，避免奇怪 mime 解析失败
    try:
        im = Image.open(io.BytesIO(data)).convert("RGB")
        buf = io.BytesIO()
        im.save(buf, format="PNG")
        return base64.b64encode(buf.getvalue()).decode("ascii")
    except Exception:
        return base64.b64encode(data).decode("ascii")

def _ocr_fallback(data: bytes) -> Optional[str]:
    #OCR兜底
    try:
        im = Image.open(io.BytesIO(data)).convert("RGB")
        txt = pytesseract.image_to_string(im, lang="chi_sim+eng")
        txt = re.sub(r"\s+", " ", txt).strip()
        return txt or None
    except Exception:
        return None

def _extract_text_from_file(name: str, data: bytes) -> str:
    name_l = (name or "").lower()

    if name_l.endswith((".txt", ".md")):
        return _safe_text(data, name)

    if name_l.endswith(".json"):
        try:
            obj = json.loads(data.decode("utf-8", "ignore"))
            return json.dumps(obj, ensure_ascii=False, indent=2)[:6000]
        except Exception:
            return _safe_text(data, name)

    if name_l.endswith(".pdf"):
        try:
            reader = PyPDF2.PdfReader(io.BytesIO(data))
            pages = []
            for i, p in enumerate(reader.pages):
                if i >= 10: break
                try:
                    pages.append(p.extract_text() or "")
                except Exception:
                    pages.append("")
            return "\n".join(pages)
        except Exception:
            return _safe_text(data, name)

    if name_l.endswith(".docx"):
        try:
            doc = docx.Document(io.BytesIO(data))
            return "\n".join([p.text for p in doc.paragraphs if p.text])
        except Exception:
            return _safe_text(data, name)

    return _safe_text(data, name)

# ============ 新增：PDF → 图片的工具函数 ============
def _pdf_bytes_to_png_bytes_list(data: bytes, max_pages=3, dpi=150):
    """
    把 PDF 文件字节转成最多 max_pages 页的 PNG 图片列表（每页返回 bytes）。
    依赖：pdf2image + pillow；系统需安装 poppler。
    """
    try:
        poppler_path = os.path.join(os.getcwd(), "poppler", "bin")  # ✅ 新增行
        imgs = convert_from_bytes(data, dpi=dpi, poppler_path=poppler_path)
        outs = []
        for im in imgs[:max_pages]:
            buf = io.BytesIO()
            im.save(buf, format="PNG")
            outs.append(buf.getvalue())
        return outs
    except Exception as e:
        print("[MM] pdf rasterize failed:", e)
        return []

# ============ 豆包识图：统一使用 OpenAI 兼容 content 列表（text + image_url） ============
async def _doubao_describe_image(bname_or_pngb64: str | bytes, data_bytes: bytes | None = None) -> Optional[str]:
    """
    两种用法：
      1) 传 PNG base64 字符串：_doubao_describe_image("iVBOR...", None)
      2) 传文件名 + 原始 bytes：_doubao_describe_image("a.png", b"...")
    统一走：
      content = [
        {"type": "text", "text": "..."},
        {"type": "image_url", "image_url": {"url": "data:image/png;base64,..." }}
      ]
    """
    import httpx, mimetypes

    #入参解析
    if data_bytes is None:
        b64_png = bname_or_pngb64 if isinstance(bname_or_pngb64, str) else bname_or_pngb64.decode()
        mime = "image/png"
    else:
        name = (bname_or_pngb64 or "image.png")
        mime, _ = mimetypes.guess_type(name)
        mime = mime or "image/png"
        # 统一转 PNG base64
        try:
            im = Image.open(io.BytesIO(data_bytes)).convert("RGB")
            buf = io.BytesIO()
            im.save(buf, format="PNG")
            b64_png = base64.b64encode(buf.getvalue()).decode("ascii")
        except Exception:
            b64_png = base64.b64encode(data_bytes).decode("ascii")

    api_base = getattr(settings, "DOUBAO_API_BASE", "") or ""
    api_key  = getattr(settings, "DOUBAO_API_KEY", "") or ""
    model    = getattr(settings, "DOUBAO_MODEL", "") or ""
    if not api_base or not api_key or not model:
        print("[MM][doubao] missing config: api_base/api_key/model")
        return None

    base = api_base.rstrip("/")
    if base.endswith("/chat/completions"):
        url = base
    elif ("/api/v3" in base) or base.endswith("/v1"):
        url = base + "/chat/completions"
    else:
        url = base + "/api/v3/chat/completions"

    headers = {"Authorization": f"Bearer {api_key}", "Content-Type": "application/json"}
    content = [
        {"type": "text", "text": "用要点列出图中关键信息（表格/图表/票据/示意图尽量结构化归纳）。"},
        {"type": "image_url", "image_url": {"url": f"data:{mime};base64,{b64_png}"}}
    ]
    payload = {
        "model": model,
        "messages": [
            {"role": "system", "content": "You are a precise multimodal analyzer."},
            {"role": "user", "content": content}
        ],
        "temperature": 0.1,
        "max_tokens": 600
    }

    try:
        async with httpx.AsyncClient(timeout=60, trust_env=True) as client:
            r = await client.post(url, headers=headers, json=payload)
            if r.status_code >= 400:
                txt = r.text[:400]
                print("[MM][doubao] HTTP", r.status_code, txt)
                return f"(豆包错误 {r.status_code}) {txt}"
            data = r.json()
            return data.get("choices", [{}])[0].get("message", {}).get("content", "")
    except Exception:
        print("[MM][doubao] failed:\n", traceback.format_exc())
        return None

async def _describe_image(name: str, data: bytes) -> str:
    desc = await _doubao_describe_image(name, data)
    if desc:
        return f"[Image:{name}] {desc}"
    txt = _ocr_fallback(data)
    if txt:
        return f"[Image:{name}] OCR: {txt[:1200]}"
    return f"[Image:{name}]（无法识别，未启用豆包或缺少 OCR）"

#多文件 → 查询增强（仅此处增强 PDF 识图）
async def summarize_files_for_query(files: List[UploadFile], user_query: str) -> str:
    """
    把用户上传的文件（含 PDF/图片等）先做“多模态摘要”，返回扩展后的查询串。
    新增：PDF → 页图像 → 豆包识图；其余逻辑保持不变。
    """
    parts = []
    for f in (files or []):
        fname = f.filename or "file"
        # 读 bytes
        try:
            try:
                b = await f.read()
            except Exception:
                b = f.file.read()
        except Exception:
            b = b""

        #专门处理 PDF：文本 + 页图像（前3页）
        if fname.lower().endswith(".pdf"):
            # 1) 文本（保留原能力）
            try:
                text = _extract_text_from_file(fname, b)
            except Exception:
                text = None
            text = re.sub(r"\s+", " ", text or "")[:4000]
            if text:
                parts.append(f"[{fname}] {text}")

            # 2) 页图像 ->调豆包识图
            try:
                page_imgs = _pdf_bytes_to_png_bytes_list(b, max_pages=3, dpi=150)
            except Exception:
                page_imgs = []
            if page_imgs:
                for idx, pb in enumerate(page_imgs, 1):
                    try:
                        page_desc = await _doubao_describe_image("page.png", pb)
                    except Exception:
                        page_desc = None
                    page_desc = re.sub(r"\s+", " ", (page_desc or ""))[:1200]
                    if page_desc:
                        parts.append(f"[{fname}#page{idx}] {page_desc}")
            else:
                parts.append(f"[{fname}]（提示：未安装 pdf2image/poppler，暂未进行图像理解）")
            continue  # PDF 已处理

        # 其他：图片直接走识图；非图片走文本抽取
        if _is_image(fname):
            text = await _describe_image(fname, b)
        else:
            text = _extract_text_from_file(fname, b)

        text = re.sub(r"\s+", " ", text or "")[:4000]
        if text:
            parts.append(text)

    merged = "\n".join(parts)[:8000]
    if not merged:
        return user_query
    return (
        f"{user_query}\n\n"
        f"（上面是用户上传的文件/图片要点；请优先根据这些线索进行检索与回答。）\n"
        f"{merged}"
    )

#主流程：RAG / Web / Compare / LLM（保持不变）
async def pipeline(query: str) -> Dict[str, Any]:
    t0 = time.time()

    # RAG
    try:
        d_s = await rag_search(query, k=getattr(settings, "RAG_TOPK", 5))
        rag_scores = [i[1] for i in d_s]
        rag_docs = [i[0].page_content+"source: "+i[0].metadata.get('source','') for i in d_s]

        rag_hits = len(rag_docs) if isinstance(rag_docs, list) else int(rag_docs or 0)
        print(f"[RAG] hits: {rag_hits}")
    except Exception:
        rag_docs, rag_hits = [], 0
        print("[RAG] failed")

    #Web（联网搜索）
    try:
        print("[WEB] start")
        web_snippets = await _maybe_call(fetch_snippets, query, topk=getattr(settings, "WEB_TOPK", 5))
        print("[WEB] done:", len(web_snippets))
    except Exception as e:
        web_snippets = []
        print("[WEB] failed:", e)

    #Compare 输入的 prompt
    bp = build_prompt(query, rag_docs, web_snippets)
    prompt = bp[0] if isinstance(bp, tuple) else bp

    cmp = compare(rag_docs, web_snippets)

    #LLM 生成
    res = llm_ask(prompt)
    ans = await res if inspect.isawaitable(res) else res
    dt = time.time() - t0
    # 路由显示
    vals = [d["rt"] for d in web_snippets if "rt" in d]
    categories = ["Weather", "Transport", "Sports", "Stock", "Cryptocurrency"]
    route = next((cat for cat in categories if cat in vals), "General RAG")
    return {
        "answer": ans,
        "sources": pack_sources(rag_docs, web_snippets),
        "compare": cmp,
        "web_answer": cmp.get("web_answer"),
        "rag_answer": cmp.get("rag_answer"),
        "diagnostics": {
            "elapsed": round(dt, 3),
            "rag_hits": rag_hits,
            "web_hits": len(web_snippets),
            "overlap": {
                "jaccard": cmp.get("jaccard"),
            },
            "route": route,
        }
    }

#FastAPI 应用与路由渲染 templates/index.html
app = FastAPI()
try:
    app.mount("/static", StaticFiles(directory="static"), name="static")
except Exception:
    pass

templates = Jinja2Templates(directory="templates")

@app.get("/", response_class=HTMLResponse)
async def home(request: Request):
    return templates.TemplateResponse("index.html", {"request": request})

# 兼容 Form/JSON/QueryString 的 /query
@app.post("/query")
async def query_api(request: Request, q: str = Form(None)):
    text = (q or "").strip()
    if not text:
        try:
            if request.headers.get("content-type", "").startswith("application/json"):
                body = await request.json()
                if isinstance(body, dict):
                    text = (body.get("q") or body.get("query") or body.get("text") or "").strip()
        except Exception:
            pass
    if not text:
        qp = request.query_params
        text = (qp.get("q") or qp.get("query") or qp.get("text") or "").strip()
    if not text:
        return JSONResponse({"error": "missing query text (支持表单 q=...，或 JSON {q|query|text})"}, status_code=400)

    result = await pipeline(text)
    return JSONResponse(result)

@app.post("/query_mm")
async def query_mm_api(
    request: Request,
    query: str = Form(None),
    q: str = Form(None),
    files: List[UploadFile] = File(None),
):
    text = (query or q or "").strip()

    if not text:
        try:
            if request.headers.get("content-type", "").startswith("application/json"):
                body = await request.json()
                if isinstance(body, dict):
                    text = (body.get("query") or body.get("q") or body.get("text") or "").strip()
        except Exception:
            pass
    if not text:
        qp = request.query_params
        text = (qp.get("query") or qp.get("q") or qp.get("text") or "").strip()

    fnames = [f.filename for f in (files or [])]
    print(f"[MM] recv files: {len(fnames)} => {fnames}")

    mm_used = bool(files) and len(files) > 0
    effective_query = text or ""
    if mm_used:
        try:
            effective_query = await summarize_files_for_query(files or [], text or "")
        except Exception:
            effective_query = text or ""

    res = await pipeline(effective_query)
    res.setdefault("diagnostics", {})
    res["diagnostics"]["mm_used"] = mm_used
    return JSONResponse(res)
