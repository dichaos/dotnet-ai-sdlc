#!/usr/bin/env python3
"""Local Zero-API-Key Hybrid RAG & .NET Architecture Guardrail stdio MCP Server (`codebase-rag`).

Runs via stdio transport directly inside Antigravity (registered in ~/.gemini/config/mcp_config.json).
Requires ZERO external API keys, vector databases, or cloud services:
- SQLite FTS5 (:memory:) BM25 lexical search (exact class, method, error, and test signatures)
- scikit-learn TF-IDF (1-2 gram) cosine similarity (conceptual PRD/ADR/codebase search)
- Reciprocal Rank Fusion (RRF) with priority boosting for `#ai-pin` / `#ai-ignore` Living Memory
  (both `docs/decisions/` and `ai-automations/rag/index.json`) and automatic `Status: Superseded` filtering
- Automatic `mtime`-based re-indexing whenever workspace files change
- Tree-Sitter AST indexing for C#, TypeScript/TSX, `.feature` BDD specs, and test suites
- Shared Tree-Sitter AST guardrail validator (`ast_parser.audit_source_guardrails`)
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import sqlite3
import sys
import threading
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

try:
    from mcp.server.mcpserver import MCPServer as FastMCP
except ImportError:
    from mcp.server.fastmcp import FastMCP  # type: ignore

try:
    from sklearn.feature_extraction.text import TfidfVectorizer
    from sklearn.metrics.pairwise import cosine_similarity

    HAS_SKLEARN = True
except ImportError:
    HAS_SKLEARN = False

try:
    from ast_parser import AST_ENGINE, HAS_TREE_SITTER, audit_source_guardrails
    from rag_graph import SymbolEdge, build_symbol_graph, query_symbol_blast_radius
except ImportError:
    from .ast_parser import AST_ENGINE, HAS_TREE_SITTER, audit_source_guardrails
    from .rag_graph import SymbolEdge, build_symbol_graph, query_symbol_blast_radius


REPO_ROOT = Path(
    os.environ.get("REPO_ROOT", str(Path(__file__).resolve().parents[2]))
).resolve()

PRUNED_DIRS = {
    "bin",
    "obj",
    "Migrations",
    "node_modules",
    "dist",
    "build",
    "test-results",
    ".git",
    ".venv",
    "venv",
    "__pycache__",
}

mcp = FastMCP("codebase-rag")


@dataclass
class KnowledgeChunk:
    """Represents a single indexed document, PRD section, ADR, Living Memory decision, test spec, or code symbol."""

    chunk_id: str
    title: str
    category: str  # "prd-specification", "decision-memory", "rag-memory", "architecture-doc", "code-symbol", "test-spec", "test-suite"
    rel_path: str
    content: str
    metadata: Dict[str, Any]


class HybridRagEngine:
    """In-memory SQLite FTS5 (BM25) + scikit-learn TF-IDF Hybrid RRF Engine with automatic mtime refresh."""

    def __init__(self, repo_root: Path) -> None:
        self.repo_root = repo_root.resolve()
        self.rag_dir = self.repo_root / "ai-automations" / "rag"
        self.docs_dir = self.repo_root / "docs"
        self.chunks: List[KnowledgeChunk] = []
        self.symbol_edges: List[SymbolEdge] = []
        self.conn = sqlite3.connect(":memory:", check_same_thread=False)
        self._lock = threading.RLock()
        self.cache_path = self.repo_root / ".agents" / ".cache" / "rag-chunks.json"
        self.vectorizer: Optional[Any] = None
        self.tfidf_matrix: Optional[Any] = None
        self._file_fingerprint: Dict[str, float] = {}
        self.rebuild_index()

    def _discover_indexable_files(self) -> List[Tuple[Path, str]]:
        """Collects root docs, PRD/ADRs, Living Memory decisions, RAG entries, source symbols, and test suites."""
        files: List[Tuple[Path, str]] = []
        seen: set[Path] = set()

        def add_file(path: Path, cat: str) -> None:
            resolved = path.resolve()
            if resolved not in seen and path.is_file():
                seen.add(resolved)
                files.append((path, cat))

        # 1. Root workspace overview (skip GEMINI.md/AGENTS.md because they are already always-on in system context)
        for root_doc in ("README.md", "ai-automations/README.md"):
            add_file(self.repo_root / root_doc, "architecture-doc")

        # 2. docs/**/*.md (PRD specifications, docs/decisions/ Living Memory, ADRs & architecture docs)
        if self.docs_dir.is_dir():
            for md_file in sorted(self.docs_dir.rglob("*.md")):
                rel = md_file.relative_to(self.repo_root).as_posix()
                if rel.startswith("docs/decisions/"):
                    add_file(md_file, "decision-memory")
                elif "prd" in md_file.name.lower():
                    add_file(md_file, "prd-specification")
                else:
                    add_file(md_file, "architecture-doc")

        # 3. ai-automations/rag/index.json and its linked markdown files
        index_json_path = self.rag_dir / "index.json"
        if index_json_path.is_file():
            add_file(index_json_path, "rag-index")
            for rag_subdir in ("errors", "decisions"):
                d = self.rag_dir / rag_subdir
                if d.is_dir():
                    for md_file in sorted(d.glob("*.md")):
                        add_file(md_file, "rag-linked-md")

        # 4. Source code, BDD .feature specs, and test suites across src/, tests/, and top-level .sln folders
        code_roots = [self.repo_root / "src", self.repo_root / "tests"]
        # Also include any sibling folder containing *.csproj when projects aren't under src/
        for child in sorted(self.repo_root.iterdir()):
            if child.is_dir() and child.name not in PRUNED_DIRS and not child.name.startswith("."):
                if child.name not in ("src", "tests", "docs", "ai-automations", "deployments", "infrastructure"):
                    if any(child.glob("*.sln")) or any(child.rglob("*.csproj")):
                        code_roots.append(child)

        for root_dir in code_roots:
            if not root_dir.is_dir():
                continue
            for root, dirs, fnames in os.walk(root_dir):
                dirs[:] = [d for d in dirs if d not in PRUNED_DIRS and not d.startswith(".")]
                norm_root = root.replace("\\", "/").lower()
                in_test_dir = "/tests/" in f"{norm_root}/" or ".tests/" in f"{norm_root}/" or norm_root.endswith("/tests")
                for fname in sorted(fnames):
                    fpath = Path(root) / fname
                    if fname.endswith(".feature"):
                        add_file(fpath, "test-spec")
                    elif fname.endswith((".g.cs", ".Designer.cs", ".feature.cs", ".d.ts")):
                        continue
                    elif in_test_dir or ".test." in fname.lower() or ".spec." in fname.lower():
                        if fname.endswith((".cs", ".ts", ".tsx", ".py")):
                            add_file(fpath, "test-suite")
                    elif fname.endswith((".cs", ".ts", ".tsx")):
                        add_file(fpath, "code-symbol")

        return files

    def _compute_fingerprint(self, files: List[Tuple[Path, str]]) -> Dict[str, float]:
        fp: Dict[str, float] = {}
        for path, _ in files:
            try:
                fp[path.relative_to(self.repo_root).as_posix()] = path.stat().st_mtime
            except OSError:
                continue
        return fp

    def refresh_if_changed(self) -> bool:
        """Automatically rebuilds the in-memory index if any tracked file was added, edited, or deleted."""
        with self._lock:
            files = self._discover_indexable_files()
            current_fp = self._compute_fingerprint(files)
            if current_fp != self._file_fingerprint:
                self.rebuild_index(files=files, fingerprint=current_fp)
                return True
            return False

    def _build_index(self) -> None:
        """Backwards-compatible alias for rebuild_index()."""
        self.rebuild_index()

    def rebuild_index(
        self,
        files: Optional[List[Tuple[Path, str]]] = None,
        fingerprint: Optional[Dict[str, float]] = None,
    ) -> None:
        """Rebuilds SQLite FTS5 and TF-IDF indices in RAM."""
        with self._lock:
            self._rebuild_index_locked(files=files, fingerprint=fingerprint)

    def _load_disk_cache(self) -> Dict[str, Dict[str, Any]]:
        if not self.cache_path.is_file():
            return {}
        try:
            data = json.loads(self.cache_path.read_text(encoding="utf-8"))
            return data if isinstance(data, dict) else {}
        except (OSError, json.JSONDecodeError):
            return {}

    def _save_disk_cache(self, cache_entries: Dict[str, Dict[str, Any]]) -> None:
        if os.environ.get("AI_SDLC_DISABLE_RAG_CACHE", "").strip().lower() in ("1", "true", "yes"):
            return
        try:
            self.cache_path.parent.mkdir(parents=True, exist_ok=True)
            self.cache_path.write_text(json.dumps(cache_entries), encoding="utf-8")
        except OSError:
            pass

    def _rebuild_index_locked(
        self,
        files: Optional[List[Tuple[Path, str]]] = None,
        fingerprint: Optional[Dict[str, float]] = None,
    ) -> None:
        if files is None:
            files = self._discover_indexable_files()
        if fingerprint is None:
            fingerprint = self._compute_fingerprint(files)

        self._file_fingerprint = fingerprint
        self.chunks.clear()

        disk_cache = self._load_disk_cache()
        new_cache: Dict[str, Dict[str, Any]] = {}

        cur = self.conn.cursor()
        cur.execute("DROP TABLE IF EXISTS fts_chunks;")
        cur.execute(
            "CREATE VIRTUAL TABLE fts_chunks "
            "USING fts5(chunk_id, title, category, rel_path, content, tokenize='porter');"
        )

        for path, category in files:
            if category == "rag-linked-md":
                continue
            rel = path.relative_to(self.repo_root).as_posix()
            mtime = fingerprint.get(rel, 0.0)
            cached = disk_cache.get(rel)
            if (
                category != "rag-index"
                and isinstance(cached, dict)
                and cached.get("mtime") == mtime
                and cached.get("category") == category
                and isinstance(cached.get("chunks"), list)
            ):
                for item in cached["chunks"]:
                    self.chunks.append(
                        KnowledgeChunk(
                            chunk_id=item["chunk_id"],
                            title=item["title"],
                            category=item["category"],
                            rel_path=item["rel_path"],
                            content=item["content"],
                            metadata=item.get("metadata") or {},
                        )
                    )
                new_cache[rel] = cached
                continue

            before_count = len(self.chunks)
            if category == "code-symbol":
                self._index_code_symbol(path)
            elif category == "rag-index":
                self._index_rag_json(path)
            elif category == "test-spec":
                self._index_plain_file(path, category="test-spec", max_len=4000)
            elif category == "test-suite":
                self._index_test_suite_file(path)
            else:
                self._index_markdown_file(path, category=category)

            if category != "rag-index":
                added = self.chunks[before_count:]
                new_cache[rel] = {
                    "mtime": mtime,
                    "category": category,
                    "chunks": [
                        {
                            "chunk_id": c.chunk_id,
                            "title": c.title,
                            "category": c.category,
                            "rel_path": c.rel_path,
                            "content": c.content,
                            "metadata": c.metadata,
                        }
                        for c in added
                    ],
                }

        self.symbol_edges = build_symbol_graph(self.repo_root, PRUNED_DIRS)

        self._save_disk_cache(new_cache)

        for chunk in self.chunks:
            cur.execute(
                "INSERT INTO fts_chunks (chunk_id, title, category, rel_path, content) VALUES (?, ?, ?, ?, ?);",
                (chunk.chunk_id, chunk.title, chunk.category, chunk.rel_path, chunk.content),
            )
        self.conn.commit()

        if HAS_SKLEARN and self.chunks:
            corpus = [f"{c.title}\n{c.rel_path}\n{c.content}" for c in self.chunks]
            self.vectorizer = TfidfVectorizer(
                analyzer="word",
                ngram_range=(1, 2),
                max_features=12000,
                lowercase=True,
            )
            self.tfidf_matrix = self.vectorizer.fit_transform(corpus)
        else:
            self.vectorizer = None
            self.tfidf_matrix = None

    def _index_rag_json(self, index_json_path: Path) -> None:
        try:
            rag_idx = json.loads(index_json_path.read_text(encoding="utf-8"))
        except Exception:
            return
        for doc in rag_idx.get("documents", []):
            doc_id = doc.get("id", "RAG-UNKNOWN")
            rel_f = doc.get("filePath", "")
            md_path = self.rag_dir / rel_f
            body = md_path.read_text(encoding="utf-8", errors="replace") if md_path.is_file() else ""
            meta = dict(doc)
            if "status: superseded" in body.lower() or str(doc.get("status", "")).lower() == "superseded":
                meta["superseded"] = True
            combined = (
                f"ID: {doc_id}\nTitle: {doc.get('title')}\n"
                f"Type: {doc.get('type')} | Action: {doc.get('action')}\n"
                f"Patterns: {', '.join(doc.get('patterns', []))}\n"
                f"Keywords: {', '.join(doc.get('keywords', []))}\n"
                f"AppliesTo: {', '.join(doc.get('appliesTo', []))}\n\n{body}"
            )
            self.chunks.append(
                KnowledgeChunk(
                    chunk_id=doc_id,
                    title=doc.get("title", doc_id),
                    category="rag-memory",
                    rel_path=f"ai-automations/rag/{rel_f}",
                    content=combined[:4500],
                    metadata=meta,
                )
            )

    def _index_markdown_file(self, path: Path, category: str) -> None:
        try:
            text = path.read_text(encoding="utf-8", errors="replace")
        except OSError:
            return
        rel_path = path.relative_to(self.repo_root).as_posix()
        split_pattern = r"(?m)^(?=#{2,4}\s+)" if category == "prd-specification" else r"(?m)^(?=##\s+)"
        max_len = 4500 if category == "prd-specification" else 3800
        sections = re.split(split_pattern, text)
        text_lower = text.lower()
        is_superseded = bool(re.search(r"status\*{0,2}\s*:\s*superseded", text_lower))
        for idx, sec in enumerate(sections):
            sec = sec.strip()
            if not sec:
                continue
            first_line = sec.splitlines()[0].lstrip("# ").strip()
            meta: Dict[str, Any] = {"file": rel_path}
            if "#ai-pin" in text_lower:
                meta["tag"] = "ai-pin"
            elif "#ai-ignore" in text_lower:
                meta["tag"] = "ai-ignore"
            if is_superseded:
                meta["superseded"] = True
            self.chunks.append(
                KnowledgeChunk(
                    chunk_id=f"{rel_path}#sec{idx}",
                    title=f"{path.name}: {first_line[:90]}",
                    category=category,
                    rel_path=rel_path,
                    content=sec[:max_len],
                    metadata=meta,
                )
            )

    def _index_plain_file(self, path: Path, category: str, max_len: int = 4000) -> None:
        try:
            text = path.read_text(encoding="utf-8", errors="replace")
        except OSError:
            return
        rel_path = path.relative_to(self.repo_root).as_posix()
        first_line = next((ln.strip() for ln in text.splitlines() if ln.strip()), path.stem)
        self.chunks.append(
            KnowledgeChunk(
                chunk_id=rel_path,
                title=f"{path.name}: {first_line[:80]}",
                category=category,
                rel_path=rel_path,
                content=text[:max_len],
                metadata={"file": rel_path},
            )
        )

    def _index_test_suite_file(self, path: Path) -> None:
        try:
            text = path.read_text(encoding="utf-8", errors="replace")
        except OSError:
            return
        rel_path = path.relative_to(self.repo_root).as_posix()
        if HAS_TREE_SITTER and path.suffix in (".cs", ".ts", ".tsx"):
            analysis = (
                AST_ENGINE.parse_csharp(text)
                if path.suffix == ".cs"
                else AST_ENGINE.parse_typescript(text, is_tsx=path.suffix == ".tsx")
            )
            type_names = [t.name for t in analysis.types]
            methods = [m for t in analysis.types for m in t.methods]
            header = (
                f"Test Suite: {rel_path}\n"
                f"Types: {', '.join(type_names) or path.stem}\n"
                f"Methods: {', '.join(methods[:25])}\n\n"
            )
            snippet = text[:2500]
            self.chunks.append(
                KnowledgeChunk(
                    chunk_id=rel_path,
                    title=f"Test: {path.stem}",
                    category="test-suite",
                    rel_path=rel_path,
                    content=(header + snippet)[:4000],
                    metadata={"file": rel_path, "types": type_names},
                )
            )
        else:
            self._index_plain_file(path, category="test-suite", max_len=3500)

    def _index_code_symbol(self, path: Path) -> None:
        """Extracts namespace, imports, type declarations, attributes, and method signatures via Tree-Sitter AST."""
        try:
            text = path.read_text(encoding="utf-8", errors="replace")
        except OSError:
            return
        rel_path = path.relative_to(self.repo_root).as_posix()

        if HAS_TREE_SITTER:
            if path.suffix == ".cs":
                analysis = AST_ENGINE.parse_csharp(text)
            else:
                analysis = AST_ENGINE.parse_typescript(text, is_tsx=path.suffix == ".tsx")

            type_names = [t.name for t in analysis.types]
            type_summaries = [
                f"{t.kind} {t.name}" + (f" : {', '.join(t.base_types)}" if t.base_types else "")
                for t in analysis.types
            ]
            all_attrs = [a for t in analysis.types for a in t.attributes]
            all_methods = [m for t in analysis.types for m in t.methods]
            summary = (
                f"File: {rel_path} (Tree-Sitter AST: {analysis.language})\n"
                f"Namespace: {analysis.namespace}\n"
                f"Imports: {', '.join(analysis.imports[:15])}\n"
                f"Declared Types: {', '.join(type_summaries) or path.stem}\n"
                f"Attributes: {', '.join(all_attrs[:12])}\n"
                f"Methods: {', '.join(all_methods[:15])}\n"
            )
            self.chunks.append(
                KnowledgeChunk(
                    chunk_id=rel_path,
                    title=f"{analysis.namespace}.{path.stem}",
                    category="code-symbol",
                    rel_path=rel_path,
                    content=summary,
                    metadata={
                        "language": analysis.language,
                        "namespace": analysis.namespace,
                        "types": type_names,
                        "imports": analysis.imports,
                    },
                )
            )
            return

        self._index_plain_file(path, category="code-symbol", max_len=2500)

    def search_hybrid(
        self,
        query: str,
        category: str = "all",
        top_k: int = 5,
        min_score: float = 0.005,
    ) -> List[Dict[str, Any]]:
        """Executes Reciprocal Rank Fusion (RRF) over SQLite FTS5 BM25 + TF-IDF Cosine Similarity + Living Memory boosts."""
        with self._lock:
            return self._search_hybrid_locked(query=query, category=category, top_k=top_k, min_score=min_score)

    def _search_hybrid_locked(
        self,
        query: str,
        category: str = "all",
        top_k: int = 5,
        min_score: float = 0.005,
    ) -> List[Dict[str, Any]]:
        self.refresh_if_changed()
        if not self.chunks:
            return []

        rrf_scores: Dict[int, float] = {}
        chunk_idx_by_id = {c.chunk_id: i for i, c in enumerate(self.chunks)}

        # 1. Lexical BM25 via SQLite FTS5 (explicit OR across tokens so multi-word queries match cleanly)
        tokens = [re.sub(r"[^\w]", "", tok) for tok in query.split()]
        tokens = [t for t in tokens if len(t) >= 2]
        if tokens:
            fts_query = " OR ".join(f'"{t}"*' for t in tokens[:12])
            try:
                cur = self.conn.cursor()
                cur.execute(
                    "SELECT chunk_id, bm25(fts_chunks) AS score "
                    "FROM fts_chunks WHERE fts_chunks MATCH ? ORDER BY score LIMIT 30;",
                    (fts_query,),
                )
                for rank, (cid, _) in enumerate(cur.fetchall(), start=1):
                    idx = chunk_idx_by_id.get(cid)
                    if idx is not None:
                        rrf_scores[idx] = rrf_scores.get(idx, 0.0) + 1.0 / (60 + rank)
            except sqlite3.Error:
                pass

        # 2. Conceptual Sparse Vector Search via TF-IDF Cosine Similarity
        if HAS_SKLEARN and self.vectorizer is not None and self.tfidf_matrix is not None:
            q_vec = self.vectorizer.transform([query])
            sims = cosine_similarity(q_vec, self.tfidf_matrix).flatten()
            for rank, idx in enumerate(sims.argsort()[::-1][:30], start=1):
                if sims[idx] > 0.01:
                    rrf_scores[int(idx)] = rrf_scores.get(int(idx), 0.0) + 1.0 / (60 + rank)

        # 3. Priority boosts & Superseded exclusion
        q_lower = query.lower()
        q_tokens = {t.lower() for t in tokens if len(t) >= 3}
        for idx, chunk in enumerate(self.chunks):
            if chunk.metadata.get("superseded"):
                rrf_scores.pop(idx, None)
                continue
            if chunk.category == "rag-memory":
                for pat in chunk.metadata.get("patterns", []):
                    try:
                        if re.search(pat, query, re.IGNORECASE):
                            rrf_scores[idx] = rrf_scores.get(idx, 0.0) + 0.5
                    except re.error:
                        pass
                for kw in chunk.metadata.get("keywords", []):
                    if kw.lower() in q_lower:
                        rrf_scores[idx] = rrf_scores.get(idx, 0.0) + 0.15
            elif chunk.category == "decision-memory" and idx in rrf_scores:
                content_lower = chunk.content.lower()
                overlap = sum(1 for t in q_tokens if t in content_lower)
                if overlap > 0:
                    rrf_scores[idx] += 0.05 * min(overlap, 4)
            elif chunk.category == "prd-specification":
                title_lower = chunk.title.lower()
                if any(tok in title_lower for tok in q_tokens):
                    rrf_scores[idx] = rrf_scores.get(idx, 0.0) + 0.08

        results: List[Dict[str, Any]] = []
        for idx in sorted(rrf_scores.keys(), key=lambda i: rrf_scores[i], reverse=True):
            if rrf_scores[idx] < min_score:
                continue
            chunk = self.chunks[idx]
            if category != "all" and chunk.category != category:
                continue
            results.append(
                {
                    "id": chunk.chunk_id,
                    "title": chunk.title,
                    "category": chunk.category,
                    "path": chunk.rel_path,
                    "rrf_score": round(rrf_scores[idx], 5),
                    "content": chunk.content,
                }
            )
            if len(results) >= max(1, min(top_k, 15)):
                break

        return results

    def get_chunk_by_id(self, chunk_id: str) -> Optional[Dict[str, Any]]:
        """Hydrates a single chunk in full by exact chunk_id (Stage 2 of progressive disclosure)."""
        with self._lock:
            self.refresh_if_changed()
            for chunk in self.chunks:
                if chunk.chunk_id == chunk_id:
                    return {
                        "id": chunk.chunk_id,
                        "title": chunk.title,
                        "category": chunk.category,
                        "path": chunk.rel_path,
                        "metadata": chunk.metadata,
                        "content": chunk.content,
                    }
            return None

    def search(self, query: str, category: str = "all", top_k: int = 5) -> List[Dict[str, Any]]:
        """Backwards-compatible alias for search_hybrid()."""
        return self.search_hybrid(query=query, category=category, top_k=top_k)

    def get_symbol_blast_radius(self, symbol_name: str, limit: int = 25) -> Dict[str, Any]:
        """Returns 1-hop implementors, DI registrations, and consumers referencing `symbol_name`."""
        with self._lock:
            self.refresh_if_changed()
            return query_symbol_blast_radius(self.symbol_edges, symbol_name, limit=limit)

    def record_living_memory(
        self,
        tag_type: str,
        target: str,
        rule_summary: str,
        rationale: str,
    ) -> Dict[str, Any]:
        """Persists an #ai-pin or #ai-ignore engineering lesson to docs/decisions/ and rebuilds RAM index."""
        clean_tag = tag_type.strip().lstrip("#").lower()
        if clean_tag not in ("ai-pin", "ai-ignore"):
            raise ValueError("tag_type must be 'ai-pin' or 'ai-ignore'.")

        decisions_dir = self.docs_dir / "decisions"
        decisions_dir.mkdir(parents=True, exist_ok=True)

        slug = re.sub(r"[^a-z0-9]+", "-", target.lower()).strip("-") or "decision"
        file_path = decisions_dir / f"{clean_tag}-{slug}.md"

        markdown_content = (
            f"# {clean_tag.upper()}: {target}\n\n"
            f"- **Tag**: `#{clean_tag}`\n"
            f"- **Status**: Active\n"
            f"- **Recorded**: {datetime.now(timezone.utc).strftime('%Y-%m-%d')}\n"
            f"- **Rule**: {rule_summary}\n\n"
            f"## Engineering Rationale\n"
            f"{rationale}\n"
        )
        file_path.write_text(markdown_content, encoding="utf-8")

        self.rebuild_index()
        return {
            "status": "indexed",
            "tag": f"#{clean_tag}",
            "file": file_path.relative_to(self.repo_root).as_posix(),
            "total_chunks": len(self.chunks),
        }

    # Backwards-compatible alias matching starter kit tests
    record_decision = record_living_memory


ENGINE = HybridRagEngine(REPO_ROOT)


def _format_progressive_hits(hits: List[Dict[str, Any]], mode: str = "summary", max_chars: int = 3200) -> List[Dict[str, Any]]:
    """Applies progressive disclosure & strict character/token budget to MCP search outputs."""
    out: List[Dict[str, Any]] = []
    used = 0
    is_summary = mode.strip().lower() != "full"
    per_hit_cap = 280 if is_summary else 1800
    for hit in hits:
        body = str(hit.get("content", "")).strip()
        if is_summary:
            snippet = " ".join(body.split())[:per_hit_cap]
            if len(body) > per_hit_cap:
                snippet += "... [call get_chunk(id) for full text]"
            entry = {
                "id": hit["id"],
                "title": hit["title"],
                "category": hit["category"],
                "path": hit["path"],
                "rrf_score": hit["rrf_score"],
                "snippet": snippet,
            }
            cost = len(snippet) + len(hit["title"]) + len(hit["path"]) + 60
        else:
            trimmed = body[:per_hit_cap]
            entry = {**hit, "content": trimmed}
            cost = len(trimmed) + 80
        if out and used + cost > max_chars:
            break
        out.append(entry)
        used += cost
    return out


@mcp.tool()
def search_hybrid_rag(
    query: str,
    category: str = "all",
    top_k: int = 5,
    mode: str = "summary",
    max_chars: int = 3200,
    min_score: float = 0.005,
) -> str:
    """Two-stage progressive Hybrid RAG search across PRD, Living Memory (#ai-pin/#ai-ignore), ADRs, BDD specs, and C#/TS AST symbols.

    Defaults to `mode="summary"` (~80% fewer tokens); call `get_chunk(chunk_id)` to expand specific hits.
    """
    hits = ENGINE.search_hybrid(query=query, category=category, top_k=top_k, min_score=min_score)
    compact = _format_progressive_hits(hits, mode=mode, max_chars=max(400, min(max_chars, 16000)))
    return json.dumps(
        {
            "query": query,
            "category": category,
            "mode": mode,
            "total_indexed_chunks": len(ENGINE.chunks),
            "returned": len(compact),
            "results": compact,
        },
        indent=2,
    )


@mcp.tool()
def get_chunk(chunk_id: str) -> str:
    """Hydrates the full text of a single chunk_id returned by `search_hybrid_rag`."""
    chunk = ENGINE.get_chunk_by_id(chunk_id)
    if chunk is None:
        return json.dumps({"error": f"Chunk '{chunk_id}' not found."}, indent=2)
    return json.dumps(chunk, indent=2)


@mcp.tool()
def get_symbol_blast_radius(symbol_name: str, limit: int = 25) -> str:
    """Returns 1-hop symbol call-graph blast radius (implementors, DI bindings, consumers) across C# & TS/TSX."""
    return json.dumps(ENGINE.get_symbol_blast_radius(symbol_name=symbol_name, limit=limit), indent=2)


@mcp.tool()
def get_feature_context_bundle(
    ticket_summary: str,
    pattern_types: Optional[List[str]] = None,
    max_chars: int = 8000,
) -> str:
    """Single-call composite context bundle (PRD + #ai-pin Living Memory + Code Symbols + Test Specs + Compact Exemplars).

    Replaces 6-10 sequential RAG/exemplar tool round-trips with 1 token-budgeted call.
    """
    budget = max(1600, min(max_chars, 20000))
    prd_hits = _format_progressive_hits(
        ENGINE.search_hybrid(ticket_summary, category="prd-specification", top_k=3),
        mode="summary",
        max_chars=int(budget * 0.25),
    )
    pin_hits = _format_progressive_hits(
        ENGINE.search_hybrid(ticket_summary, category="decision-memory", top_k=4)
        + ENGINE.search_hybrid(ticket_summary, category="rag-memory", top_k=3),
        mode="summary",
        max_chars=int(budget * 0.25),
    )
    symbol_hits = _format_progressive_hits(
        ENGINE.search_hybrid(ticket_summary, category="code-symbol", top_k=5),
        mode="summary",
        max_chars=int(budget * 0.25),
    )
    test_hits = _format_progressive_hits(
        ENGINE.search_hybrid(ticket_summary, category="test-spec", top_k=2)
        + ENGINE.search_hybrid(ticket_summary, category="test-suite", top_k=2),
        mode="summary",
        max_chars=int(budget * 0.15),
    )

    exemplars: List[Dict[str, Any]] = []
    for ptype in (pattern_types or [])[:4]:
        try:
            raw_ex = json.loads(get_canonical_exemplar(ptype))
            if "error" not in raw_ex:
                raw_ex["source_preview"] = str(raw_ex.get("source_preview", ""))[:600]
                exemplars.append(raw_ex)
        except json.JSONDecodeError:
            pass

    blast_radius: List[Dict[str, Any]] = []
    for sym_hit in symbol_hits[:3]:
        sym_name = Path(str(sym_hit.get("file", ""))).stem
        if sym_name:
            br = ENGINE.get_symbol_blast_radius(sym_name, limit=8)
            if br.get("total_impacted_edges", 0) > 0:
                blast_radius.append(br)

    return json.dumps(
        {
            "ticket_summary": ticket_summary[:240],
            "budget_chars": budget,
            "prd_hits": prd_hits,
            "ai_pins_and_rag": pin_hits,
            "code_symbols": symbol_hits,
            "blast_radius": blast_radius,
            "test_specs_and_suites": test_hits,
            "exemplars": exemplars,
        },
        indent=2,
    )


def _render_ticket_bundle_markdown(ticket_id: str, bundle: Dict[str, Any]) -> str:
    lines = [
        f"# Shared Ticket Context Bundle — `{ticket_id}`",
        "",
        f"- **Generated (UTC):** `{bundle.get('generated_at_utc', '')}`",
        f"- **Summary:** {bundle.get('ticket_summary', '')}",
        f"- **Budget:** `{bundle.get('budget_chars', 0)}` chars (use `search_hybrid_rag` / `get_chunk` for targeted on-demand follow-ups)",
        "",
    ]

    def _append_section(title: str, items: List[Dict[str, Any]]) -> None:
        lines.append(f"## {title}")
        if not items:
            lines.append("_None matched._")
            lines.append("")
            return
        for it in items:
            cid = it.get("id", "")
            path = it.get("file", "")
            heading = it.get("heading", "")
            snippet = str(it.get("snippet") or it.get("content") or "").strip()
            lines.append(f"- **`{path}`** (`{heading}` — chunk `{cid}`): {snippet}")
        lines.append("")

    _append_section("PRD & Specification Hits", list(bundle.get("prd_hits") or []))
    _append_section("Living Memory (`#ai-pin` / `#ai-ignore` & ADRs)", list(bundle.get("ai_pins_and_rag") or []))
    _append_section("Relevant Code Symbols", list(bundle.get("code_symbols") or []))
    _append_section("Existing Test Specs & Suites", list(bundle.get("test_specs_and_suites") or []))

    exemplars = list(bundle.get("exemplars") or [])
    if exemplars:
        lines.append("## Canonical Exemplars")
        for ex in exemplars:
            lines.append(f"### `{ex.get('pattern_type', '')}` (`{ex.get('canonical_file', 'fallback')}`)")
            for r in ex.get("rules") or []:
                lines.append(f"- {r}")
            lines.append("")

    return "\n".join(lines).rstrip() + "\n"


@mcp.tool()
def materialize_ticket_context_bundle(
    ticket_id: str,
    ticket_summary: str,
    pattern_types: Optional[List[str]] = None,
    max_chars: int = 8000,
) -> str:
    """Materializes a single shared, read-only ticket context snapshot under `.agents/.cache/tickets/<slug>/`.

    Allows QA, Enricher, Fixer, and parallel agents working the same ticket to share one consistent,
    token-budgeted context pack while retaining `search_hybrid_rag` / `get_chunk` for on-demand lookups.
    """
    slug = re.sub(r"[^a-zA-Z0-9._-]+", "-", ticket_id.strip()).strip("-") or "ticket"
    raw_bundle = json.loads(
        get_feature_context_bundle(
            ticket_summary=ticket_summary,
            pattern_types=pattern_types,
            max_chars=max_chars,
        )
    )
    raw_bundle["ticket_id"] = slug
    raw_bundle["generated_at_utc"] = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")

    out_dir = ENGINE.repo_root / ".agents" / ".cache" / "tickets" / slug
    out_dir.mkdir(parents=True, exist_ok=True)

    json_text = json.dumps(raw_bundle, indent=2) + "\n"
    md_text = _render_ticket_bundle_markdown(slug, raw_bundle)
    json_path = out_dir / "context-bundle.json"
    md_path = out_dir / "context-bundle.md"
    json_path.write_text(json_text, encoding="utf-8")
    md_path.write_text(md_text, encoding="utf-8")

    digest = hashlib.sha256(json_text.encode("utf-8")).hexdigest()
    return json.dumps(
        {
            "status": "materialized",
            "ticket_id": slug,
            "json_path": json_path.relative_to(ENGINE.repo_root).as_posix(),
            "markdown_path": md_path.relative_to(ENGINE.repo_root).as_posix(),
            "sha256": digest,
            "budget_chars": raw_bundle["budget_chars"],
            "counts": {
                "prd_hits": len(raw_bundle.get("prd_hits") or []),
                "ai_pins_and_rag": len(raw_bundle.get("ai_pins_and_rag") or []),
                "code_symbols": len(raw_bundle.get("code_symbols") or []),
                "test_specs_and_suites": len(raw_bundle.get("test_specs_and_suites") or []),
                "exemplars": len(raw_bundle.get("exemplars") or []),
            },
        },
        indent=2,
    )


def _find_first_matching_file(repo_root: Path, patterns: Tuple[str, ...]) -> Optional[Path]:
    for pat in patterns:
        matches = sorted(repo_root.glob(pat))
        for m in matches:
            if m.is_file() and "/bin/" not in m.as_posix() and "/obj/" not in m.as_posix():
                return m
    return None


@mcp.tool()
def get_canonical_exemplar(pattern_type: str) -> str:
    """Returns canonical file paths, mandatory .NET architectural rules, and live source previews for this repository.

    Args:
        pattern_type: One of 'controller' ('api-controller'), 'query-handler' ('repository'), 'command-handler', 'ef-entity' ('domain-model'), 'logging-loki', 'bdd-step', 'architecture-test', or 'ui-widget'.
    """
    catalog = {
        "controller": {
            "globs": ("src/**/Controllers/*Controller.cs", "**/Controllers/*Controller.cs"),
            "rules": [
                "Inherit ControllerBase, decorate with [ApiController] and [Route(\"api/[controller]\")].",
                "Inject ONLY interfaces (segregated I*Queries / command handlers); NEVER inject concrete DbContext.",
                "Place request/response DTOs in dedicated files under Models/ or Contracts/ (SA1402: 1 type per file).",
            ],
            "fallback": "using Microsoft.AspNetCore.Mvc;\n\nnamespace App.Api.Controllers;\n\n[ApiController]\n[Route(\"api/[controller]\")]\npublic sealed class SampleController : ControllerBase\n{\n    private readonly ISampleQueries _queries;\n    public SampleController(ISampleQueries queries) => _queries = queries;\n}",
        },
        "query-handler": {
            "globs": ("src/**/*QueryHandler.cs", "src/**/*Queries.cs", "**/*QueryHandler.cs"),
            "rules": [
                "Read-only CQRS queries must inject read-only IReadDbContext and use .AsNoTracking().",
                "NEVER inject write contexts or call SaveChanges/SaveChangesAsync inside a query handler.",
                "Keep 1 top-level C# type per file matching the filename (SA1402).",
            ],
            "fallback": "using System.Threading.Tasks;\n\nnamespace App.Application.Queries;\n\npublic sealed class GetSampleQueryHandler\n{\n    private readonly IAppReadDbContext _readDb;\n    public GetSampleQueryHandler(IAppReadDbContext readDb) => _readDb = readDb;\n}",
        },
        "command-handler": {
            "globs": ("src/**/*CommandHandler.cs", "**/*CommandHandler.cs"),
            "rules": [
                "Encapsulate domain state transitions inside aggregate methods rather than public property setters.",
                "Use TimeProvider for deterministic time-window logic in unit tests.",
            ],
            "fallback": "using System;\n\nnamespace App.Application.Commands;\n\npublic sealed class CreateSampleCommandHandler\n{\n    private readonly IAppWriteDbContext _writeDb;\n    private readonly TimeProvider _clock;\n    public CreateSampleCommandHandler(IAppWriteDbContext writeDb, TimeProvider clock)\n    {\n        _writeDb = writeDb;\n        _clock = clock;\n    }\n}",
        },
        "ef-entity": {
            "globs": ("src/**/*.Domain/**/*.cs", "src/**/Entities/*.cs"),
            "rules": [
                "Domain entities must have ZERO references to Microsoft.AspNetCore.Mvc.",
                "Protect invariants with private setters and explicit domain methods.",
            ],
            "fallback": "namespace App.Domain.Entities;\n\npublic sealed class Order\n{\n    public Guid Id { get; private set; }\n    public string Status { get; private set; } = \"Draft\";\n    public void Submit() => Status = \"Submitted\";\n}",
        },
        "logging-loki": {
            "globs": ("src/**/LokiLoggerConfigurationExtensions.cs", "**/LokiLoggerConfigurationExtensions.cs"),
            "rules": [
                "Keep Loki stream labels low-cardinality (app, service_name, environment, level).",
                "Attach TraceId, RequestPath, StatusCode, and ErrorCategory as structured metadata.",
            ],
            "fallback": "// Wire Serilog + Grafana Loki using LokiLoggerConfigurationExtensions.AddPlatformLokiLogging(builder.Configuration, \"my-api\");",
        },
        "bdd-step": {
            "globs": ("tests/**/*BDD.Tests/**/*Steps*.cs", "tests/**/Steps/*.cs"),
            "rules": [
                "Use Reqnroll (using Reqnroll;) and xUnit; NEVER import deprecated TechTalk.SpecFlow.",
                "Scope bindings cleanly ([Binding], [Scope(Feature = \"...\")]), anchor regexes (^...$), and use ([^\"]*) captures.",
                "Inject TimeProvider for deterministic time-window tests.",
            ],
            "fallback": "using Reqnroll;\nusing Xunit;\n\nnamespace App.BDD.Tests.Steps;\n\n[Binding]\npublic sealed class SampleSteps\n{\n    [Given(@\"^the service is ready$\")]\n    public void GivenReady() => Assert.True(true);\n}",
        },
        "architecture-test": {
            "globs": ("tests/**/*Architecture.Tests/ArchitectureTests.cs", "**/ArchitectureTests.cs"),
            "rules": [
                "Enforce controller conventions, interface-only controller DI, Domain purity, and CQRS read/write segregation.",
            ],
            "fallback": "// See docs/CODE_STRUCTURE.md and ArchitectureTests.cs.template for Roslyn/reflection checks.",
        },
        "ui-widget": {
            "globs": ("src/**/*.Web/src/hooks/*.ts", "src/**/*.Web/src/components/*.tsx"),
            "rules": [
                "Hydrate data dynamically from API endpoints; zero hardcoded business/tenant arrays.",
                "Prefer SSE/WebSockets/SignalR over polling loops.",
            ],
            "fallback": "// Dynamic React/TypeScript hook fetching API state without hardcoded entity lists.",
        },
    }

    aliases = {
        "api-controller": "controller",
        "repository": "query-handler",
        "domain-model": "ef-entity",
        "dapper-query": "query-handler",
        "mediator": "command-handler",
        "sse-realtime": "ui-widget",
    }

    key = aliases.get(pattern_type.strip().lower(), pattern_type.strip().lower())
    if key not in catalog:
        return json.dumps(
            {
                "error": f"Unknown pattern_type '{pattern_type}'.",
                "valid_types": list(catalog.keys()) + list(aliases.keys()),
            },
            indent=2,
        )

    info = catalog[key]
    found = _find_first_matching_file(REPO_ROOT, info["globs"])
    if found is not None:
        canon_path = found.relative_to(REPO_ROOT).as_posix()
        snippet = "\n".join(found.read_text(encoding="utf-8", errors="replace").splitlines()[:70])
    else:
        canon_path = info["globs"][0]
        snippet = info["fallback"]

    return json.dumps(
        {
            "pattern_type": key,
            "canonical_path": canon_path,
            "mandatory_rules": info["rules"],
            "source_preview": snippet,
        },
        indent=2,
    )


@mcp.tool()
def validate_code_against_guardrails(target_rel_path: str, code_content: str) -> str:
    """Validates proposed C# or TypeScript/TSX code against Tree-Sitter AST guardrails.

    Args:
        target_rel_path: Repository-relative path where the file will be saved.
        code_content: Full source code of the proposed file.
    """
    report = audit_source_guardrails(target_rel_path, code_content, repo_root=REPO_ROOT)
    return json.dumps(report, indent=2)


def _memory_write_blocked_reason() -> str:
    role = os.environ.get("AI_SDLC_AGENT_ROLE", "").strip().lower()
    ro = os.environ.get("AI_SDLC_READONLY_MEMORY", "").strip().lower() in ("1", "true", "yes")
    if ro or role in ("sre", "sre-anomaly", "sre-error-log", "sre-slow-query"):
        return (
            "Living Memory writes are blocked for automated/read-only SRE roles to prevent indirect prompt-injection poisoning. "
            "Record #ai-pin / #ai-ignore decisions only during human-approved Gate 2 or PR review."
        )
    return ""


@mcp.tool()
def record_living_memory_decision(
    tag_type: str,
    target: str,
    rule_summary: str,
    rationale: str,
) -> str:
    """Persists a permanent #ai-pin or #ai-ignore engineering lesson to docs/decisions/ and immediately re-indexes RAM.

    Args:
        tag_type: Either 'ai-pin' or 'ai-ignore'.
        target: Concise topic or symbol name.
        rule_summary: Single-sentence rule future agents must obey.
        rationale: Detailed engineering explanation for why this rule exists.
    """
    blocked = _memory_write_blocked_reason()
    if blocked:
        return json.dumps({"status": "denied", "error": blocked}, indent=2)
    result = ENGINE.record_living_memory(
        tag_type=tag_type,
        target=target,
        rule_summary=rule_summary,
        rationale=rationale,
    )
    return json.dumps(result, indent=2)


@mcp.tool()
def record_rag_decision(
    doc_id: str,
    title: str,
    doc_type: str,
    action: str,
    patterns: List[str],
    keywords: List[str],
    applies_to: List[str],
    rationale_markdown: str,
    source_pr: str = "Local Agent Learning",
) -> str:
    """Saves a structured error rule or architectural decision into ai-automations/rag/ and rebuilds the live Hybrid RAG index."""
    blocked = _memory_write_blocked_reason()
    if blocked:
        return json.dumps({"status": "denied", "error": blocked}, indent=2)
    rag_dir = ENGINE.rag_dir
    subdir = "errors" if doc_type == "error-ignore" else "decisions"
    slug = re.sub(r"[^a-z0-9]+", "-", title.lower()).strip("-")
    rel_file = f"{subdir}/{slug}.md"
    full_md_path = rag_dir / rel_file
    full_md_path.parent.mkdir(parents=True, exist_ok=True)
    full_md_path.write_text(rationale_markdown, encoding="utf-8")

    index_json_path = rag_dir / "index.json"
    if index_json_path.is_file():
        data = json.loads(index_json_path.read_text(encoding="utf-8"))
    else:
        data = {"version": "1.0.0", "description": "Local AI-SDLC RAG Index", "documents": []}

    docs = [d for d in data.get("documents", []) if d.get("id") != doc_id]
    entry = {
        "id": doc_id,
        "title": title,
        "filePath": rel_file,
        "type": doc_type,
        "action": action,
        "patterns": patterns,
        "keywords": keywords,
        "appliesTo": applies_to,
        "sourcePr": source_pr,
        "lastUpdated": datetime.now(timezone.utc).strftime("%Y-%m-%d"),
    }
    docs.append(entry)
    data["documents"] = docs
    index_json_path.write_text(json.dumps(data, indent=2), encoding="utf-8")

    ENGINE.rebuild_index()
    return json.dumps(
        {"status": "recorded_and_reindexed", "entry": entry, "total_chunks": len(ENGINE.chunks)},
        indent=2,
    )


if __name__ == "__main__":
    if "--self-test" in sys.argv:
        print(f"Indexed {len(ENGINE.chunks)} chunks from {REPO_ROOT}")
        cats: Dict[str, int] = {}
        for c in ENGINE.chunks:
            cats[c.category] = cats.get(c.category, 0) + 1
        print("Category breakdown:", json.dumps(cats, indent=2))
        print(
            validate_code_against_guardrails(
                "src/Api/Controllers/TestController.cs",
                "using TechTalk.SpecFlow;\npublic class A {}\npublic class B {}",
            )
        )
        sys.exit(0)
    if "--write-ticket-bundle" in sys.argv:
        parser = argparse.ArgumentParser(description="Materialize a shared ticket context bundle.")
        parser.add_argument("--write-ticket-bundle", required=True, dest="ticket_id")
        parser.add_argument("--summary", required=True, help="Ticket summary/query")
        parser.add_argument("--patterns", default="", help="Comma-separated exemplar pattern types")
        parser.add_argument("--max-chars", type=int, default=8000)
        cli_args = parser.parse_args()
        patterns = [p.strip() for p in cli_args.patterns.split(",") if p.strip()] or None
        print(
            materialize_ticket_context_bundle(
                ticket_id=cli_args.ticket_id,
                ticket_summary=cli_args.summary,
                pattern_types=patterns,
                max_chars=cli_args.max_chars,
            )
        )
        sys.exit(0)
    mcp.run()
