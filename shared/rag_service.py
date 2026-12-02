"""Document RAG: structure-aware chunking, pluggable embeddings, Qdrant (local/cloud) and ACL filtering.
The ACL filter runs INSIDE the vector query, so restricted chunks never leave the store."""
from __future__ import annotations
import csv, hashlib, re, uuid
from dataclasses import dataclass
from pathlib import Path

import numpy as np
from qdrant_client import QdrantClient, models

from . import config
from .security import neutralise_untrusted

_TOKEN = re.compile(r"[a-z0-9]+")
_STOP = {"the", "a", "an", "of", "to", "and", "or", "is", "are", "in", "on", "for", "by", "be", "it", "as", "at", "with", "that", "this", "what", "how", "when", "does", "do"}


class HashingEmbedder:
    """Offline, deterministic bag-of-words embedder (signed feature hashing, unigrams + bigrams)."""
    name = "hashing"

    def __init__(self, dim: int = config.EMBEDDING_DIM):
        self.dim = dim

    def embed(self, texts: list[str]) -> list[list[float]]:
        out = []
        for t in texts:
            toks = [w for w in _TOKEN.findall(t.lower()) if w not in _STOP]
            feats = toks + [f"{a}_{b}" for a, b in zip(toks, toks[1:])]
            v = np.zeros(self.dim, dtype=np.float32)
            for f in feats:
                h = int(hashlib.md5(f.encode()).hexdigest(), 16)
                v[h % self.dim] += 1.0 if (h >> 64) & 1 else -1.0
            n = np.linalg.norm(v)
            out.append((v / n if n else v).tolist())
        return out


class STEmbedder:
    def __init__(self, model: str = config.EMBEDDING_MODEL):
        from sentence_transformers import SentenceTransformer  # pip install sentence-transformers
        self.m = SentenceTransformer(model)
        self.name, self.dim = model, self.m.get_sentence_embedding_dimension()

    def embed(self, texts: list[str]) -> list[list[float]]:
        return self.m.encode(texts, normalize_embeddings=True).tolist()


def get_embedder():
    return STEmbedder() if config.EMBEDDING_BACKEND == "sentence-transformers" else HashingEmbedder()


def get_client() -> QdrantClient:
    if config.QDRANT_URL:
        return QdrantClient(url=config.QDRANT_URL, api_key=config.QDRANT_API_KEY or None)
    Path(config.QDRANT_PATH).mkdir(parents=True, exist_ok=True)
    return QdrantClient(path=config.QDRANT_PATH)


# ---------------------------------------------------------------- loading + chunking
def _read(path: Path) -> str:
    ext = path.suffix.lower()
    if ext in (".md", ".txt"):
        return path.read_text(encoding="utf-8")
    if ext == ".docx":
        import docx  # pip install python-docx
        return "\n".join(p.text for p in docx.Document(str(path)).paragraphs)
    if ext == ".pdf":
        from pypdf import PdfReader  # pip install pypdf
        return "\n".join(p.extract_text() or "" for p in PdfReader(str(path)).pages)
    raise ValueError(f"unsupported file type {ext}")


def chunk_by_structure(text: str, max_chars: int = 900) -> list[tuple[str, str]]:
    """Split on markdown headings (## ...). Plain text falls back to ALL-CAPS headings / blank lines."""
    parts, cur_title, cur = [], "Introduction", []
    for line in text.splitlines():
        m = re.match(r"^#{1,3}\s+(.*)", line) or (re.match(r"^([A-Z][A-Z \-]{3,})$", line.strip()) if line.strip() else None)
        if m:
            if "".join(cur).strip(): parts.append((cur_title, "\n".join(cur).strip()))
            cur_title, cur = m.group(1).strip().title(), []
        else:
            cur.append(line)
    if "".join(cur).strip(): parts.append((cur_title, "\n".join(cur).strip()))
    out = []
    for title, body in parts:
        body = re.sub(r"\n> Synthetic demonstration document.*", "", body).strip()
        while len(body) > max_chars:  # split long sections on paragraph boundaries
            cut = body.rfind("\n\n", 0, max_chars); cut = cut if cut > 200 else max_chars
            out.append((title, body[:cut].strip())); body = body[cut:].strip()
        if body: out.append((title, body))
    return out


@dataclass
class Hit:
    source_id: str          # e.g. SOP-SEW-001#escalation-rule
    document_id: str
    title: str
    section: str
    version: str
    department: str
    classification: str
    score: float
    text: str
    flagged_injection: bool = False


def ingest(rebuild: bool = True) -> dict:
    """Idempotent: deterministic point IDs (uuid5 of doc+section+index) => no duplicates on re-run."""
    emb, client = get_embedder(), get_client()
    if rebuild and client.collection_exists(config.QDRANT_COLLECTION):
        client.delete_collection(config.QDRANT_COLLECTION)
    if not client.collection_exists(config.QDRANT_COLLECTION):
        client.create_collection(config.QDRANT_COLLECTION,
                                 vectors_config=models.VectorParams(size=emb.dim, distance=models.Distance.COSINE))
        if config.QDRANT_URL:  # payload indexes only matter on a server / Qdrant Cloud
            client.create_payload_index(config.QDRANT_COLLECTION, "acl_roles", models.PayloadSchemaType.KEYWORD)
    cat = config.DATA_DIR / "metadata" / "document_catalog.csv"
    points, n_docs = [], 0
    for row in csv.DictReader(open(cat)):
        text = _read(config.DOCS_DIR / row["path"]); n_docs += 1
        for i, (section, body) in enumerate(chunk_by_structure(text)):
            slug = re.sub(r"[^a-z0-9]+", "-", section.lower()).strip("-")
            sid = f"{row['document_id']}#{slug}"
            points.append((sid, body, dict(
                source_id=sid, document_id=row["document_id"], title=row["title"], section=section,
                version=row["version"], department=row["department"], classification=row["classification"],
                acl_roles=row["acl_roles"].split(","), text=body, source_path=row["path"])))
    vecs = emb.embed([f"{p[2]['title']} - {p[2]['section']}\n{p[1]}" for p in points])
    client.upsert(config.QDRANT_COLLECTION, points=[
        models.PointStruct(id=str(uuid.uuid5(uuid.NAMESPACE_URL, p[0])), vector=v, payload=p[2])
        for p, v in zip(points, vecs)])
    n = client.count(config.QDRANT_COLLECTION).count
    client.close()
    return {"documents": n_docs, "chunks": n, "embedder": emb.name, "collection": config.QDRANT_COLLECTION}


def search(query: str, role: str, department: str | None = None, top_k: int = config.RAG_TOP_K,
           min_score: float = config.RAG_MIN_SCORE) -> list[Hit]:
    must = [models.FieldCondition(key="acl_roles", match=models.MatchValue(value=role))]   # ACL pre-filter
    if department:
        must.append(models.FieldCondition(key="department", match=models.MatchValue(value=department)))
    emb, client = get_embedder(), get_client()
    try:
        res = client.query_points(config.QDRANT_COLLECTION, query=emb.embed([query])[0],
                                  query_filter=models.Filter(must=must), limit=top_k, with_payload=True).points
    finally:
        client.close()
    hits = []
    for r in res:
        if r.score < min_score:
            continue
        p = r.payload
        safe_text, flagged = neutralise_untrusted(p["text"])
        hits.append(Hit(p["source_id"], p["document_id"], p["title"], p["section"], p["version"], p["department"],
                        p["classification"], round(float(r.score), 3), safe_text, flagged))
    return hits
