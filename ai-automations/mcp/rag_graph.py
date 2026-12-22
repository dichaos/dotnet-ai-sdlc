#!/usr/bin/env python3
"""Local Symbol Call-Graph & Blast-Radius Indexer + Ticket Bundle Renderer (`rag_graph.py`).

Byte-for-byte shared core across `dotnet-ai-sdlc` and `Emphasis`.
Extracts lightweight 1-hop symbol edges (interface implementations, constructor DI injections,
and cross-file type references) across C# and TypeScript/TSX files with zero external API keys.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Dict, Iterable, List, Set

_CS_TYPE_DECL = re.compile(
    r"\b(?:class|record|struct|interface)\s+([A-Za-z_][A-Za-z0-9_]*)(?:<[^>]+>)?(?:\s*:\s*([^{;]+))?",
    re.MULTILINE,
)
_CS_CTOR_PARAM = re.compile(r"\b(I[A-Z][A-Za-z0-9_]*)(?:<[^>]+>)?\s+[a-z_][A-Za-z0-9_]*\b")
_CS_DI_REG = re.compile(
    r"\bAdd(?:Scoped|Transient|Singleton)\s*<\s*([A-Za-z_][A-Za-z0-9_]*)\s*,\s*([A-Za-z_][A-Za-z0-9_]*)\s*>",
)
_TS_IMPORT_SYM = re.compile(r"import\s+\{([^}]+)\}\s+from\s+['\"]([^'\"]+)['\"]")


@dataclass(frozen=True)
class SymbolEdge:
    source_file: str
    source_symbol: str
    target_symbol: str
    edge_type: str  # "implements" | "injects" | "di_registration" | "imports"


def extract_edges_from_csharp(rel_path: str, code: str) -> List[SymbolEdge]:
    edges: List[SymbolEdge] = []
    primary_symbol = Path(rel_path).stem

    for m in _CS_TYPE_DECL.finditer(code):
        sym = m.group(1)
        primary_symbol = sym
        bases_raw = (m.group(2) or "").strip()
        if bases_raw:
            for base in bases_raw.split(","):
                clean = base.strip().split("<")[0].split(".")[-1].split()[0]
                if clean and clean[0].isupper() and clean not in ("ControllerBase", "Exception", "Attribute", "object"):
                    edges.append(SymbolEdge(rel_path, sym, clean, "implements"))

    for m in _CS_DI_REG.finditer(code):
        iface, impl = m.group(1), m.group(2)
        edges.append(SymbolEdge(rel_path, impl, iface, "di_registration"))

    seen_inj: Set[str] = set()
    for m in _CS_CTOR_PARAM.finditer(code):
        iface = m.group(1)
        if iface != primary_symbol and iface not in seen_inj:
            seen_inj.add(iface)
            edges.append(SymbolEdge(rel_path, primary_symbol, iface, "injects"))

    return edges


def extract_edges_from_typescript(rel_path: str, code: str) -> List[SymbolEdge]:
    edges: List[SymbolEdge] = []
    src_sym = Path(rel_path).stem
    for m in _TS_IMPORT_SYM.finditer(code):
        raw_names = m.group(1)
        for item in raw_names.split(","):
            sym = item.strip().split(" as ")[0].strip()
            if sym and sym[0].isalpha():
                edges.append(SymbolEdge(rel_path, src_sym, sym, "imports"))
    return edges


def build_symbol_graph(repo_root: Path, skip_dirs: Iterable[str]) -> List[SymbolEdge]:
    """Scans workspace C# and TypeScript/TSX sources and builds a deterministic edge list."""
    skip = set(skip_dirs)
    edges: List[SymbolEdge] = []
    for ext in ("*.cs", "*.ts", "*.tsx"):
        for fpath in sorted(repo_root.rglob(ext)):
            if any(part in skip for part in fpath.parts) or fpath.name.endswith(".d.ts"):
                continue
            try:
                code = fpath.read_text(encoding="utf-8", errors="ignore")
                rel = fpath.relative_to(repo_root).as_posix()
            except OSError:
                continue
            if fpath.suffix == ".cs":
                edges.extend(extract_edges_from_csharp(rel, code))
            else:
                edges.extend(extract_edges_from_typescript(rel, code))
    return edges


def query_symbol_blast_radius(
    edges: List[SymbolEdge],
    symbol_name: str,
    limit: int = 25,
) -> Dict[str, Any]:
    """Returns 1-hop implementors, DI registrations, and consumers/callers referencing `symbol_name`."""
    target = symbol_name.strip()
    target_lower = target.lower()
    implementors: List[Dict[str, str]] = []
    consumers: List[Dict[str, str]] = []
    di_bindings: List[Dict[str, str]] = []
    dependencies: List[Dict[str, str]] = []

    for e in edges:
        if e.target_symbol.lower() == target_lower:
            rec = {"symbol": e.source_symbol, "file": e.source_file, "edge": e.edge_type}
            if e.edge_type == "implements":
                implementors.append(rec)
            elif e.edge_type == "di_registration":
                di_bindings.append(rec)
            else:
                consumers.append(rec)
        elif e.source_symbol.lower() == target_lower:
            dependencies.append({"symbol": e.target_symbol, "file": e.source_file, "edge": e.edge_type})

    return {
        "symbol": target,
        "implementors": implementors[:limit],
        "di_registrations": di_bindings[:limit],
        "consumers": consumers[:limit],
        "outgoing_dependencies": dependencies[:limit],
        "total_impacted_edges": len(implementors) + len(di_bindings) + len(consumers),
    }
