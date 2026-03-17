# ingest_unstructured.py
import os
import uuid
from pathlib import Path
from typing import List

from unstructured.partition.auto import partition
from unstructured.chunking.title import chunk_by_title
from unstructured.staging.base import elements_to_json

import chromadb
from chromadb.utils import embedding_functions
from chromadb.utils.embedding_functions.sentence_transformer_embedding_function import SentenceTransformerEmbeddingFunction
from sentence_transformers import SentenceTransformer

DATA_DIR = Path("data")
DOC_DIR = DATA_DIR / "docs"
DB_PATH = str(DATA_DIR / "chroma")  # Chroma 持久化目录
COLLECTION = "searchx_rag"
os.environ['ANONYMIZED_TELEMETRY'] = 'False'

LOCAL_MODEL_DIR = r".\model\multilingual-e5-small"
MODEL_DIR = "intfloat/multilingual-e5-small"

EMBED_MODEL = os.getenv(LOCAL_MODEL_DIR)
if EMBED_MODEL is None:
    EMBED_MODEL = MODEL_DIR

# 选择中文嵌入模型
EMB = SentenceTransformerEmbeddingFunction(
    model_name=EMBED_MODEL,
    normalize_embeddings=True,  # 与 cosine 相似度匹配
)

def parse_file(fp: Path):
    """
    用 Unstructured 自动解析，返回 Elements 列表。
    会自动识别 pdf/docx/pptx/html/md/txt/image 等。
    """
    print(f"[parse] {fp.name}")
    els = partition(
        filename=str(fp),
        languages=["en", "zh"],
        # 可按需要开启/关闭 OCR、hi_res 等；默认自动
        # strategy="hi_res",
    )
    return els

def elements_to_chunks(els) -> List[str]:
    """
    把 Elements 按标题/层级合并为较长段落，避免碎片化。
    也可改为按字数合并（比如 512~1000 字）。
    """
    chunks = []
    for ch in chunk_by_title(els, max_characters=800, combine_text_under_n_chars=80):
        txt = ch.text.strip()
        if not txt:
            continue
        # 过滤一些噪声
        if len(txt) < 20:
            continue
        chunks.append(txt)
    return chunks

def main():
    client = chromadb.PersistentClient(path=DB_PATH)
    #rebuild and refresh
    client.delete_collection(name=COLLECTION)
    coll = client.get_or_create_collection(
        name=COLLECTION,
        embedding_function=EMB,
        metadata={"hnsw:space": "cosine"},
    )

    added = 0
    for fp in sorted(DOC_DIR.glob("**/*")):
        if not fp.is_file():
            continue
        # 跳过隐藏/缓存
        if fp.name.startswith("."):
            continue

        try:
            els = parse_file(fp)
            chunks = elements_to_chunks(els)
            if not chunks:
                print(f"[skip] no chunks: {fp.name}")
                continue

            ids = [str(uuid.uuid4()) for _ in chunks]
            metadatas = [{"source": str(fp), "idx": i} for i, _ in enumerate(chunks)]

            coll.add(
                ids=ids,
                documents=chunks,
                metadatas=metadatas,
            )
            added += len(chunks)
            print(f"[add] {fp.name}: {len(chunks)} chunks")
        except Exception as e:
            print(f"[err] {fp.name}: {e}")

    print(f"\n完成：共写入 {added} 个文本块到 Chroma（{DB_PATH} / {COLLECTION}）")

if __name__ == "__main__":
    os.makedirs("data/chroma", exist_ok=True)
    os.makedirs("data/docs", exist_ok=True)
    main()