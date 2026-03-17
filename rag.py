# rag.py 加载 Chroma 的 RAG 搜索
from __future__ import annotations
from pathlib import Path
from typing import List, Dict, Any
import os

from langchain_chroma import Chroma
from langchain_core.documents import Document
from langchain_huggingface import HuggingFaceEmbeddings
import chromadb
import time  # 新增：计时调试

# 路径统一：以 rag.py 所在目录为基准，指向 data/chroma
os.environ["ANONYMIZED_TELEMETRY"] = "False"
#os.environ.setdefault("CHROMA_TELEMETRY_IMPLEMENTATION", "none")
ROOT = Path(__file__).resolve().parent
DB_DIR = str((ROOT / "data" / "chroma").resolve())

# 可通过环境变量覆盖
COLLECTION   = os.getenv("RAG_COLLECTION", "searchx_rag")
LOCAL_MODEL_DIR = r".\model\multilingual-e5-small"

MODEL_DIR = "intfloat/multilingual-e5-small"

EMBED_MODEL = os.getenv(LOCAL_MODEL_DIR)
if EMBED_MODEL is None:
    EMBED_MODEL = MODEL_DIR

TOP_K = int(os.getenv("RAG_TOP_K", "5"))

# 关闭 Chroma 遥测减少噪音日志
os.environ.setdefault("ANONYMIZED_TELEMETRY", "False")
os.environ.setdefault("CHROMA_TELEMETRY_IMPLEMENTATION", "none")
# 全局嵌入实例
_embeddings = None  # 缓存

def get_embeddings() -> HuggingFaceEmbeddings:
    """ 懒加载：只初始化一次 """
    global _embeddings
    if _embeddings is None:
        start_time = time.time()
        print(f"[RAG] 开始加载嵌入模型: {EMBED_MODEL}")
        try:
            _embeddings = HuggingFaceEmbeddings(
                model_name=EMBED_MODEL,
                model_kwargs={'device': 'cpu'},  #GPU 改 cuda
                encode_kwargs={'normalize_embeddings': True}
            )
            load_time = time.time() - start_time
            print(f"[RAG] 模型加载完成，用时 {load_time:.2f}s")
        except Exception as e:
            print(f"[RAG] 模型加载失败: {e}")

            _embeddings = HuggingFaceEmbeddings(model_name="all-MiniLM-L6-v2")
            print("[RAG] 切换到兜底模型: all-MiniLM-L6-v2")
    return _embeddings

def _load_store() -> Chroma:
    """
    创建/加载 Chroma 向量库：
      - persist_directory: data/chroma
      - collection_name:  searchx_rag
      - embedding_model:  与 ingest 保持一致（HuggingFaceEmbeddings）
    """
    emb = get_embeddings()
    store = Chroma(
        collection_name=COLLECTION,
        persist_directory=DB_DIR,
        embedding_function=emb,
    )
    return store

def _fmt(docs) -> List[Dict[str, Any]]:
    out: List[Dict[str, Any]] = []
    for d in docs or []:
        try:
            out.append({"content": d.page_content, "meta": d.metadata or {}})
        except Exception:
            out.append({
                "content": getattr(d, "page_content", "") or str(d),
                "meta": getattr(d, "metadata", {}) or {}
            })
    return out

async def rag_search(query: str, k: int = TOP_K) -> List[tuple[Document, float]]:
    """
    主入口：相似度检索；异常详细打印并兜底空列表。
    """
    try:
        store = _load_store()

        ''''# 先尝试最常用的接口
        try:
            docs = store.similarity_search(query, k=k)
            return _fmt(docs)
        except Exception as e1:
            print("[RAG] similarity_search failed:", repr(e1))
            # 换另一种接口再试
        '''
        try:
            return store.similarity_search_with_score(query, k=k)
            '''
            #e.g.
            [
            ("hello world, I am a generative AI assistant, ... Thank you.", 0.7514),
            ("Malia has got married... Finally she leaves her husband.", 0.2386)],
            ("The flight has been postponed due to bad weather... Sorry for you travellers.", 0.8003)
            ]
            '''
        except Exception as e2:
            print("[RAG] similarity_search_with_score failed:", repr(e2))
            raise

    except Exception as e:
        import traceback
        print("[RAG] failed:", repr(e))
        traceback.print_exc()
        return []