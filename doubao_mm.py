# doubao_mm.py —— 多模态预处理（图片 / PDF / DOCX / TXT / MD / JSON）
# 作用：读取用户上传的文件，把可视内容转为 image_url（data URI），文本抽取为 text，一起发给豆包做“检索提示+要点摘要”。

import os, io, re, json, base64, mimetypes
from typing import List, Dict, Optional
import httpx
from config import settings

# 可选依赖（不强制）
try:
    import PyPDF2  # pip install PyPDF2
except Exception:
    PyPDF2 = None

try:
    import docx  # from python-docx  pip install python-docx
except Exception:
    docx = None

# PDF 页图像转换
# pip install pdf2image pillow；系统需安装 poppler（Linux: apt-get install -y poppler-utils）
try:
    from pdf2image import convert_from_path
    PDF2IMAGE_AVAILABLE = True
except Exception:
    PDF2IMAGE_AVAILABLE = False

IMAGE_EXTS = {".png", ".jpg", ".jpeg", ".webp", ".bmp", ".gif", ".tiff"}
PDF_EXTS   = {".pdf"}
DOCX_EXTS  = {".docx"}
TEXT_EXTS  = {".txt", ".md", ".json"}

# 工具
def enabled() -> bool:
    return bool(settings.DOUBAO_API_BASE and settings.DOUBAO_API_KEY and settings.DOUBAO_MODEL)

def _is_image(path: str) -> bool:
    ext = os.path.splitext(path or "")[1].lower()
    if ext in IMAGE_EXTS:
        return True
    mt, _ = mimetypes.guess_type(path or "")
    return (mt or "").startswith("image/")

def _b64_data_uri(mime: str, data: bytes) -> str:
    return f"data:{mime};base64," + base64.b64encode(data).decode("utf-8")

def _read_text_file(path: str, limit=6000) -> str:
    try:
        with open(path, "r", encoding="utf-8", errors="ignore") as f:
            return f.read()[:limit] or "(空文件)"
    except Exception as e:
        return f"(读取文本失败: {e}) 文件名: {os.path.basename(path)}"

def _read_docx_text(path: str, limit=6000) -> str:
    if not docx:
        return f"(未安装 python-docx，无法解析 DOCX) 文件名: {os.path.basename(path)}"
    try:
        d = docx.Document(path)
        ps = [p.text for p in d.paragraphs if p.text]
        return ("\n".join(ps))[:limit] or "(DOCX 提取为空)"
    except Exception as e:
        return f"(DOCX 解析失败: {e}) 文件名: {os.path.basename(path)}"

def _read_pdf_text(path: str, limit=6000) -> str:
    if not PyPDF2:
        return f"(未安装 PyPDF2，无法解析 PDF 文本) 文件名: {os.path.basename(path)}"
    try:
        reader = PyPDF2.PdfReader(path)
        pages = []
        for i, p in enumerate(reader.pages):
            if i >= 10: break
            try:
                pages.append(p.extract_text() or "")
            except Exception:
                pages.append("")
        txt = "\n".join(pages).strip()
        if not txt:
            return "(PDF 文本为空/可能是扫描件)"
        return txt[:limit]
    except Exception as e:
        return f"(PDF 解析失败: {e}) 文件名: {os.path.basename(path)}"

def _pdf_pages_to_data_uris(path: str, max_pages=3, dpi=150) -> List[str]:
    """把 PDF 前 max_pages 页转换成 PNG data URI（若 pdf2image 不可用则返回空列表）"""
    if not PDF2IMAGE_AVAILABLE:
        return []
    try:
        imgs = convert_from_path(path, dpi=dpi, first_page=1, last_page=None)
        uris = []
        for im in imgs[:max_pages]:
            buf = io.BytesIO()
            im.save(buf, format="PNG")
            uris.append(_b64_data_uri("image/png", buf.getvalue()))
        return uris
    except Exception:
        return []

def _normalize_base_url(base: str) -> str:
    base = (base or "").rstrip("/")
    # 已经到 /chat/completions 就直接用
    if base.endswith("/chat/completions"):
        return base
    # 识别 /api/v3 或 /v1
    if "/api/v3" in base or base.endswith("/v1"):
        return base + "/chat/completions"
    # 默认走 Ark v3 风格
    return base + "/api/v3/chat/completions"

def _json_sanitize(text: str) -> Dict:
    """尽量从模型输出里扣出 JSON 对象"""
    try:
        text = text.strip()
        # 直解析
        try:
            obj = json.loads(text)
        except Exception:
            # 扣大括号
            s, e = text.find("{"), text.rfind("}")
            if s >= 0 and e > s:
                obj = json.loads(text[s:e+1])
            else:
                return {}
        if not isinstance(obj, dict):
            return {}
        obj.setdefault("queries", [])
        obj.setdefault("summary", "")
        obj.setdefault("entities", [])
        return obj
    except Exception:
        return {}

# 主函数
async def preprocess(files: List[str], user_query: str = "") -> Dict:
    """
    输入：文件路径列表 + 用户问题
    输出：dict = {"queries":[...], "summary":"...", "entities":[...]}
    """
    if not enabled() or not files:
        return {}

    # 1) 组装多模态 content：文本 + 图像（data URI）
    mm_content = [{
        "type": "text",
        "text": (
            "你是信息抽取与检索提示生成器。阅读用户问题与附件内容，"
            "只输出 JSON：{\"queries\":[...],\"summary\":\"...\",\"entities\":[...]}"
        )
    }]

    for p in files:
        ext = os.path.splitext(p)[1].lower()

        if _is_image(p):
            try:
                with open(p, "rb") as f:
                    data = f.read()
                mime, _ = mimetypes.guess_type(p)
                mime = mime or "image/png"
                mm_content.append({"type": "image_url", "image_url": {"url": _b64_data_uri(mime, data)}})
            except Exception as e:
                mm_content.append({"type": "text", "text": f"[IMAGE:{os.path.basename(p)}] 读取失败：{e}"})

        elif ext in PDF_EXTS:
            # 文本
            pdf_text = _read_pdf_text(p)
            if pdf_text:
                mm_content.append({"type": "text", "text": f"[PDF:{os.path.basename(p)}]\n" + pdf_text})
            # 页图像（关键）：前 3 页 chunking
            uris = _pdf_pages_to_data_uris(p, max_pages=3, dpi=150)
            if uris:
                for u in uris:
                    mm_content.append({"type": "image_url", "image_url": {"url": u}})
            else:
                mm_content.append({"type": "text", "text": "(提示) 未安装 pdf2image/poppler，无法把 PDF 转图像；仅发送了文本。"})

        elif ext in DOCX_EXTS:
            mm_content.append({"type": "text", "text": f"[DOCX:{os.path.basename(p)}]\n" + _read_docx_text(p)})

        elif ext in TEXT_EXTS:
            # JSON 也当文本发，避免丢字段
            mm_content.append({"type": "text", "text": f"[TEXT:{os.path.basename(p)}]\n" + _read_text_file(p)})

        else:
            mm_content.append({"type": "text", "text": f"[UNSUPPORTED:{os.path.basename(p)}]（未解析内容）"})

    mm_content.append({"type": "text", "text": f"用户问题：{user_query or '(未提供)'}"})

    # 2) 调豆包
    url = _normalize_base_url(settings.DOUBAO_API_BASE)
    headers = {
        "Authorization": f"Bearer {settings.DOUBAO_API_KEY}",
        "Content-Type": "application/json",
    }
    payload = {
        "model": settings.DOUBAO_MODEL,
        "messages": [
            {"role": "system", "content": "You are a precise multimodal extractor for search."},
            {"role": "user", "content": mm_content}
        ],
        "temperature": 0.2,
        "max_tokens": 800
    }

    try:
        async with httpx.AsyncClient(timeout=60, trust_env=True) as client:
            r = await client.post(url, headers=headers, json=payload)
            if r.status_code >= 400:
                # 返回给上游，便于定位
                return {
                    "queries": [],
                    "summary": f"(豆包错误 {r.status_code}) {r.text[:500]}",
                    "entities": []
                }
            data = r.json()
            text = data.get("choices", [{}])[0].get("message", {}).get("content", "") or ""
            return _json_sanitize(text)
    except Exception as e:
        return {"queries": [], "summary": f"(调用失败: {e})", "entities": []}
