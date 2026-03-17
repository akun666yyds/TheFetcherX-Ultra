# fuse.py —— 新鲜度加权 + 解释不一致 + 引用打包
from typing import List, Dict
import datetime as dt, re

def _norm(s: str) -> set:
    s = re.sub(r"\s+", " ", s or "")
    return set([t for t in re.split(r"[\s,.;:!?，。；：！、]+", s.lower()) if len(t) >= 2])

def compare(rag_hits: List[str], web_hits: List[Dict]) -> Dict:
    rag_text = "\n".join(rag_hits or [])
    web_text = "\n".join([(w.get("snippet") or "") for w in (web_hits or [])])
    A, B = _norm(rag_text), _norm(web_text)
    inter = A & B
    jacc = (len(inter) / max(1, len(A | B)))
    return {"rag_answer": rag_text, "web_answer": web_text, "overlap_tokens": len(inter), "jaccard": round(jacc, 3)}

def _freshness_score(date_str: str | None, half_life_days: int = 90) -> float:
    """日期越近分越高，半衰期默认 90 天（≈每 3 个月减半）。"""
    if not date_str: return 0.2  # 未知日期给较低但非零的分
    try:
        d = dt.date.fromisoformat(date_str)
    except Exception:
        return 0.2
    days = (dt.date.today() - d).days
    days = max(0, days)
    # 指数衰减：score = 0.2 + 0.8 * exp(-ln2 * days/half_life)
    import math
    return 0.2 + 0.8 * math.exp(-math.log(2) * days / max(1, half_life_days))

def rerank_web(web_hits: List[Dict]) -> List[Dict]:
    """按新鲜度优先排序（若同等，再按原始顺序）。"""
    return sorted(web_hits or [], key=lambda w: _freshness_score(w.get("date")), reverse=True)

def build_prompt(query: str, rag_hits: List[str], web_hits: List[Dict]) -> str:
    web_hits = rerank_web(web_hits)
    rag_ctx = "\n".join(rag_hits or []) or "(无)"
    web_ctx = "\n".join([f"[{w.get('site','') or w.get('title','')} | {w.get('date','未知日期')}] {w.get('snippet','')}" for w in web_hits]) or "(无)"
    return f"""你是专业检索助手。请综合回答下面问题，并遵循：
1) 优先参考“网页摘要”中**日期更近**的来源；若与“本地资料”冲突，请明确指出差异并以更新的来源为准。
2) 对于联网搜索，仅基于搜索到的结果提供的材料作答，不要编造。
3) 最后使用“参考：”列出关键来源（含站点/日期）。

[本地资料 RAG]
{rag_ctx}

[网页摘要 Web（已按新鲜度排序）]
{web_ctx}

问题：{query}
"""

def pack_sources(rag_hits: List[str], web_hits: List[Dict]) -> list:
    src = []
    if rag_hits:
        src.append({"type": "local", "count": len(rag_hits)})
    for w in (web_hits or [])[:5]:
        src.append({"type":"web","title":w.get("title",""),"url":w.get("url",""),"site":w.get("site",""),"date":w.get("date")})
    return src
