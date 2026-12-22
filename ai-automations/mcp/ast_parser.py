"""Deterministic Tree-Sitter AST Parser & Guardrail Inspector for .NET & TypeScript.

Provides sub-12ms UTF-8 byte-safe AST analysis for C# and TypeScript/TSX:
1. Exact top-level type extraction ignoring comments and string literals.
2. Strict SA1402 compliance (1 top-level type per C# file outside tests/Migrations).
3. Layer isolation (Domain layer cannot import EF Core or ASP.NET Core; configurable assembly/project bans).
4. CQRS & SOLID checks:
   - Controllers must never reference concrete DbContext subclasses.
   - *QueryHandler.cs / *Queries.cs must remain read-only (no WriteDbContext or SaveChanges*).
   - Direct raw DB connection instantiation detection (DIP guardrail).
5. Configurable banned imports via `ai-automations/rules/devsecops.config.json` (e.g. deprecated `TechTalk.SpecFlow`).
6. Shared single source of truth used by both `hybrid_rag_mcp.py`, `triad_evaluator.py`, and `.agents/hooks.json`.
"""

from __future__ import annotations

import re
import sys
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Dict, List, Optional

ORCH_DIR = Path(__file__).resolve().parents[1] / "orchestration"
if str(ORCH_DIR) not in sys.path:
    sys.path.insert(0, str(ORCH_DIR))

from ai_sdlc_common import (  # noqa: E402
    load_devsecops_config,
    normalize_layer_boundaries,
    strip_csharp_comments,
)

try:
    from tree_sitter import Language, Node, Parser
    import tree_sitter_c_sharp as tscsharp
    import tree_sitter_typescript as tstypescript

    CS_LANG = Language(tscsharp.language())
    TS_LANG = Language(tstypescript.language_typescript())
    TSX_LANG = Language(tstypescript.language_tsx())
    HAS_TREE_SITTER = True
except ImportError:
    HAS_TREE_SITTER = False
    Node = Any  # type: ignore


CSHARP_TYPE_NODES = (
    "class_declaration",
    "interface_declaration",
    "record_declaration",
    "enum_declaration",
    "struct_declaration",
    "record_struct_declaration",
)

TS_TYPE_NODES = (
    "class_declaration",
    "interface_declaration",
    "type_alias_declaration",
    "enum_declaration",
)

DEFAULT_CS_BANNED_IMPORTS = ["TechTalk.SpecFlow"]
DEFAULT_TS_BANNED_IMPORTS = ["moment"]


@dataclass
class TypeInfo:
    kind: str  # class, record, interface, enum, struct, type_alias
    name: str
    is_top_level: bool
    line: int = 1
    base_types: List[str] = field(default_factory=list)
    attributes: List[str] = field(default_factory=list)
    methods: List[str] = field(default_factory=list)


CSharpTypeInfo = TypeInfo


@dataclass
class AstAnalysis:
    language: str = "unknown"
    namespace: str = "Global"
    imports: List[str] = field(default_factory=list)
    types: List[TypeInfo] = field(default_factory=list)
    direct_db_instantiations: List[str] = field(default_factory=list)
    has_parse_errors: bool = False

    @property
    def usings(self) -> List[str]:
        """Backwards-compatible alias for C# using directives."""
        return self.imports


CSharpAstAnalysis = AstAnalysis


class AstParserEngine:
    """Deterministic C# and TypeScript/TSX AST Analyzer."""

    def __init__(self) -> None:
        if HAS_TREE_SITTER:
            self.cs_parser = Parser(CS_LANG)
            self.ts_parser = Parser(TS_LANG)
            self.tsx_parser = Parser(TSX_LANG)
        else:
            self.cs_parser = None
            self.ts_parser = None
            self.tsx_parser = None

    @staticmethod
    def _decode(code_bytes: bytes, node: Node) -> str:
        """Safely slices UTF-8 bytes by Tree-Sitter byte offsets and decodes to str."""
        return code_bytes[node.start_byte : node.end_byte].decode("utf-8", errors="replace").strip()

    @staticmethod
    def _has_real_tsx_syntax_error(root: Node, code_bytes: bytes) -> bool:
        """Distinguishes real TS/TSX syntax errors from tree-sitter-typescript bare '&' JSX text quirks."""
        if not root.has_error:
            return False

        def walk(node: Node) -> bool:
            if node.type == "ERROR":
                snippet = code_bytes[node.start_byte : node.end_byte].decode("utf-8", errors="replace").strip()
                parent_type = node.parent.type if node.parent is not None else ""
                if snippet.startswith("&") and parent_type in ("jsx_element", "jsx_text", "jsx_fragment"):
                    return False
                return True
            if node.is_missing:
                return True
            for child in node.children:
                if walk(child):
                    return True
            return False

        return walk(root)

    def parse_csharp(self, source_code: str) -> AstAnalysis:
        analysis = AstAnalysis(language="csharp")
        if not HAS_TREE_SITTER or not self.cs_parser:
            return analysis

        code_bytes = source_code.encode("utf-8")
        tree = self.cs_parser.parse(code_bytes)
        root = tree.root_node
        analysis.has_parse_errors = root.has_error

        self._walk_csharp(root, code_bytes, analysis, is_top_level=True)
        return analysis

    def _walk_csharp(
        self,
        node: Node,
        code_bytes: bytes,
        analysis: AstAnalysis,
        is_top_level: bool,
    ) -> None:
        if node.type == "using_directive":
            parts = [
                self._decode(code_bytes, child)
                for child in node.children
                if child.type in ("identifier", "qualified_name")
            ]
            if parts:
                analysis.imports.append(".".join(parts))
            return

        if node.type in ("namespace_declaration", "file_scoped_namespace_declaration"):
            for child in node.children:
                if child.type in ("identifier", "qualified_name"):
                    analysis.namespace = self._decode(code_bytes, child)
                    break
            for child in node.children:
                if child.type not in ("namespace", "identifier", "qualified_name", ";"):
                    self._walk_csharp(child, code_bytes, analysis, is_top_level=True)
            return

        if node.type in CSHARP_TYPE_NODES:
            name_node = node.child_by_field_name("name")
            type_name = self._decode(code_bytes, name_node) if name_node else "Unknown"

            base_types: List[str] = []
            bases_node = node.child_by_field_name("bases")
            if bases_node:
                raw_bases = self._decode(code_bytes, bases_node)
                base_types = [b.strip() for b in raw_bases.lstrip(":").split(",") if b.strip()]

            attributes = [
                self._decode(code_bytes, child)
                for child in node.children
                if child.type == "attribute_list"
            ]

            methods: List[str] = []
            body_node = node.child_by_field_name("body")
            if not body_node:
                for ch in node.children:
                    if ch.type == "declaration_list":
                        body_node = ch
                        break

            if body_node:
                for member in body_node.children:
                    if member.type == "method_declaration":
                        m_name = member.child_by_field_name("name")
                        m_type = member.child_by_field_name("type")
                        ret = self._decode(code_bytes, m_type) if m_type else "void"
                        name = self._decode(code_bytes, m_name) if m_name else "Method"
                        methods.append(f"{ret} {name}")

            analysis.types.append(
                TypeInfo(
                    kind=node.type.replace("_declaration", ""),
                    name=type_name,
                    is_top_level=is_top_level,
                    line=node.start_point[0] + 1,
                    base_types=base_types,
                    attributes=attributes,
                    methods=methods,
                )
            )

            if body_node:
                for member in body_node.children:
                    if member.type in CSHARP_TYPE_NODES:
                        self._walk_csharp(member, code_bytes, analysis, is_top_level=False)
                    else:
                        self._walk_csharp_db_creations(member, code_bytes, analysis)
            return

        if node.type in ("object_creation_expression", "implicit_object_creation_expression"):
            self._check_db_creation(node, code_bytes, analysis)
            return

        for child in node.children:
            self._walk_csharp(child, code_bytes, analysis, is_top_level)

    def _walk_csharp_db_creations(self, node: Node, code_bytes: bytes, analysis: AstAnalysis) -> None:
        if node.type in ("object_creation_expression", "implicit_object_creation_expression"):
            self._check_db_creation(node, code_bytes, analysis)
        for child in node.children:
            self._walk_csharp_db_creations(child, code_bytes, analysis)

    def _check_db_creation(self, node: Node, code_bytes: bytes, analysis: AstAnalysis) -> None:
        type_node = node.child_by_field_name("type")
        if type_node:
            t_name = self._decode(code_bytes, type_node)
            if t_name in ("NpgsqlConnection", "SqlConnection", "SqliteConnection", "MySqlConnection"):
                analysis.direct_db_instantiations.append(t_name)

    def parse_typescript(self, source_code: str, is_tsx: bool = False) -> AstAnalysis:
        analysis = AstAnalysis(language="tsx" if is_tsx else "typescript")
        parser = self.tsx_parser if is_tsx else self.ts_parser
        if not HAS_TREE_SITTER or not parser:
            return analysis

        code_bytes = source_code.encode("utf-8")
        tree = parser.parse(code_bytes)
        root = tree.root_node
        analysis.has_parse_errors = (
            self._has_real_tsx_syntax_error(root, code_bytes) if is_tsx else root.has_error
        )

        for child in root.children:
            if child.type == "import_statement":
                source_node = child.child_by_field_name("source")
                if source_node:
                    mod = self._decode(code_bytes, source_node).strip("'\"")
                    analysis.imports.append(mod)
            elif child.type == "export_statement":
                decl = child.child_by_field_name("declaration")
                if decl is not None:
                    self._record_ts_declaration(decl, code_bytes, analysis)
            else:
                self._record_ts_declaration(child, code_bytes, analysis)

        return analysis

    def _record_ts_declaration(self, node: Node, code_bytes: bytes, analysis: AstAnalysis) -> None:
        if node.type in TS_TYPE_NODES:
            name_node = node.child_by_field_name("name")
            type_name = self._decode(code_bytes, name_node) if name_node else "Unknown"
            analysis.types.append(
                TypeInfo(
                    kind=node.type.replace("_declaration", ""),
                    name=type_name,
                    is_top_level=True,
                    line=node.start_point[0] + 1,
                )
            )


AST_ENGINE = AstParserEngine()


def load_guardrail_config(repo_root: Optional[Path] = None) -> Dict[str, Any]:
    """Loads optional AST guardrail overrides from ai-automations/rules/devsecops.config.json."""
    return load_devsecops_config(repo_root=repo_root)


def _extract_brace_body(code: str, open_brace_idx: int) -> str:
    depth = 0
    for idx in range(open_brace_idx, len(code)):
        ch = code[idx]
        if ch == "{":
            depth += 1
        elif ch == "}":
            depth -= 1
            if depth == 0:
                return code[open_brace_idx + 1 : idx]
    return ""


def audit_test_smells(norm_path: str, code: str) -> List[str]:
    """Deterministic 0-token Test-Smell AST Gate blocking hollow/theater and flaky tests."""
    violations: List[str] = []
    lower = norm_path.lower()
    is_test_file = (
        "/tests/" in f"/{lower}"
        or ".tests/" in lower
        or lower.endswith(("tests.cs", "test.cs", ".test.ts", ".test.tsx", ".spec.ts"))
    )
    if not is_test_file:
        return violations

    if lower.endswith(".cs"):
        uncommented = strip_csharp_comments(code)

        # 1. Tautological assertions
        if re.search(r"\bAssert\.(?:True\s*\(\s*true\s*\)|False\s*\(\s*false\s*\))", uncommented):
            violations.append(
                f"Test Smell Violation in '{norm_path}': Tautological assertion (Assert.True(true)/Assert.False(false)) detected. "
                "Assert concrete domain output, HTTP status, or state transitions."
            )
        if re.search(r'\bAssert\.Equal\s*\(\s*(\d+|"[^"]*")\s*,\s*\1\s*\)', uncommented):
            violations.append(
                f"Test Smell Violation in '{norm_path}': Tautological Assert.Equal(literal, same literal) detected."
            )

        # 2. Swallowed empty catch blocks masking failures
        if re.search(r"\bcatch\b(?:\s*\([^)]*\))?\s*\{\s*\}", uncommented):
            violations.append(
                f"Test Smell Violation in '{norm_path}': Empty swallowed catch block in test file masks failures."
            )

        # 3. Thread.Sleep flakiness
        if re.search(r"\bThread\.Sleep\s*\(", uncommented):
            violations.append(
                f"Test Smell Violation in '{norm_path}': Thread.Sleep(...) introduces flaky timing tests. "
                "Use TimeProvider or deterministic async synchronization."
            )

        # 4. Assertionless [Fact] / [Theory] test methods
        assert_re = re.compile(
            r"\b(?:Assert\.|\.Should\b|\.Verify(?:All|NoOtherCalls)?\s*\(|Throws(?:Async)?\s*[<(]|EnsureSuccessStatusCode\s*\()",
        )
        method_re = re.compile(
            r"\[(?:Fact|Theory)(?:\s*\([^)]*\))?\]\s*(?:\[[^\]]+\]\s*)*(?:public|internal|private)?\s*(?:static\s+)?(?:async\s+)?[\w<>.,\s]+\s+([A-Za-z_][A-Za-z0-9_]*)\s*\([^)]*\)\s*(?:=>|\{)",
        )
        for m in method_re.finditer(uncommented):
            method_name = m.group(1)
            tok = uncommented[m.end() - 1]
            if tok == "{":
                body = _extract_brace_body(uncommented, m.end() - 1)
            else:
                semi = uncommented.find(";", m.end())
                body = uncommented[m.end() : semi if semi != -1 else len(uncommented)]
            if not assert_re.search(body):
                violations.append(
                    f"Test Smell Violation in '{norm_path}': Test method '{method_name}' contains no assertions (assertionless test)."
                )
    elif lower.endswith((".ts", ".tsx")):
        uncommented = re.sub(r"/\*[\s\S]*?\*/|//[^\r\n]*", " ", code)
        if re.search(r"\bexpect\s*\(\s*true\s*\)\s*\.toBe\s*\(\s*true\s*\)", uncommented):
            violations.append(
                f"Test Smell Violation in '{norm_path}': Tautological expect(true).toBe(true) detected."
            )
        if re.search(r"\bcatch\b(?:\s*\([^)]*\))?\s*\{\s*\}", uncommented):
            violations.append(
                f"Test Smell Violation in '{norm_path}': Empty swallowed catch block in test file masks failures."
            )

    return violations


def audit_source_guardrails(
    file_path: str,
    code: str,
    banned_imports: List[str] | None = None,
    max_ts_types: int = 8,
    repo_root: Optional[Path] = None,
    require_tree_sitter: bool = True,
) -> Dict[str, Any]:
    """Audits source code against .NET / TypeScript architectural and modularity guardrails.

    Returns a dictionary with keys: target_path, passed, violation_count, violations, top_level_types.
    """
    norm_path = file_path.replace("\\", "/").lstrip("./")
    violations: List[str] = []
    top_level_types: List[Dict[str, Any]] = []
    cfg = load_guardrail_config(repo_root)

    # 1. Tailwind v4 config ban when tailwind_v4_no_legacy_config is enabled (default True)
    if cfg.get("tailwind_v4_no_legacy_config", True) and norm_path.endswith(("tailwind.config.js", "postcss.config.js")):
        violations.append(
            "Tailwind v4 uses @tailwindcss/vite in CSS; do not create tailwind.config.js or postcss.config.js."
        )

    is_test_or_migration = any(
        seg in f"/{norm_path.lower()}" for seg in ("/tests/", ".tests/", "/migrations/", ".test.", ".spec.")
    )

    if norm_path.endswith(".cs") and not norm_path.endswith((".feature.cs", ".g.cs", ".Designer.cs")):
        if require_tree_sitter and not HAS_TREE_SITTER:
            violations.append(
                "AST Engine Unavailable: tree-sitter / tree-sitter-c-sharp is not installed in the active Python environment. "
                "Install requirements.txt so SA1402 and CQRS guardrails cannot be silently bypassed."
            )
            return {
                "target_path": norm_path,
                "passed": False,
                "violation_count": len(violations),
                "violations": violations,
                "top_level_types": top_level_types,
            }

        cs_banned = (
            banned_imports
            if banned_imports is not None
            else list(cfg.get("banned_csharp_imports", DEFAULT_CS_BANNED_IMPORTS))
        )
        layer_boundaries = normalize_layer_boundaries(cfg.get("layer_boundaries"))

        analysis = AST_ENGINE.parse_csharp(code)
        effective_imports = list(analysis.imports)
        if not effective_imports:
            effective_imports = re.findall(r"(?m)^\s*using\s+(?:static\s+)?([A-Za-z0-9_.]+)\s*;", code)

        if analysis.has_parse_errors:
            violations.append(f"Syntax Error: C# parser reported syntax errors in '{norm_path}'.")

        for imp in effective_imports:
            for banned in cs_banned:
                if imp == banned or imp.startswith(f"{banned}."):
                    hint = " Use Reqnroll ('using Reqnroll;') instead." if banned == "TechTalk.SpecFlow" else ""
                    violations.append(f"Banned Import Violation in '{norm_path}': '{imp}' is forbidden.{hint}")

            for rule in layer_boundaries:
                path_matches = rule.get("source_path_contains", [])
                forbidden_prefixes = rule.get("forbidden_imports", [])
                if any(seg in f"/{norm_path}" or seg in norm_path for seg in path_matches):
                    for fp in forbidden_prefixes:
                        if imp == fp or imp.startswith(f"{fp}."):
                            violations.append(
                                f"Layer Boundary Violation in '{norm_path}': module must NEVER reference '{imp}'."
                            )

        # Default Domain layer isolation check (if not already covered by layer_boundaries)
        if "/Domain/" in f"/{norm_path}" or ".Domain/" in norm_path:
            for imp in effective_imports:
                if imp.startswith("Microsoft.EntityFrameworkCore") or imp.startswith("Microsoft.AspNetCore"):
                    msg = f"Layer Boundary Violation in '{norm_path}': Domain layer cannot import '{imp}'."
                    if not any(imp in v and "Layer Boundary Violation" in v for v in violations):
                        violations.append(msg)

        top_types = [t for t in analysis.types if t.is_top_level]
        top_level_types = [{"kind": t.kind, "name": t.name, "line": t.line} for t in top_types]
        if not is_test_or_migration and len(top_types) > 1:
            names = ", ".join(f"{t.kind} {t.name}" for t in top_types)
            violations.append(
                f"SA1402 Violation in '{norm_path}': Found {len(top_types)} top-level types ({names}). "
                "Split each top-level type into its own dedicated file."
            )

        if not is_test_or_migration and "ConnectionFactory" not in norm_path and analysis.direct_db_instantiations:
            calls = ", ".join(sorted(set(analysis.direct_db_instantiations)))
            violations.append(
                f"DIP/CQRS Violation in '{norm_path}': Do not instantiate {calls} directly. "
                "Use EF Core via segregated I*Queries / IReadDbContext / IWriteDbContext or an injected factory."
            )

        # CQRS & SOLID structural guardrails (comment-stripped; allows interface I*DbContext, blocks concrete *DbContext)
        if not is_test_or_migration:
            uncommented = strip_csharp_comments(code)
            if "/Controllers/" in f"/{norm_path}":
                for match in re.finditer(r"\b([A-Za-z0-9_]*DbContext)\s+[A-Za-z_]", uncommented):
                    ctx_type = match.group(1)
                    # Ignore C# interface naming convention (IReadDbContext, IAppDbContext, etc.)
                    if len(ctx_type) >= 2 and ctx_type[0] == "I" and ctx_type[1].isupper():
                        continue
                    violations.append(
                        f"CQRS/SOLID Violation in '{norm_path}': Controllers must NEVER inject concrete DbContext '{ctx_type}'. "
                        "Inject segregated I*Queries interfaces and command dispatchers/handlers."
                    )
                    break
            if norm_path.endswith(("QueryHandler.cs", "Queries.cs")):
                if re.search(r"\bI[A-Za-z0-9_]*WriteDbContext\b", uncommented) or any(
                    tok in uncommented for tok in (".SaveChanges(", ".SaveChangesAsync(")
                ):
                    violations.append(
                        f"CQRS Read/Write Violation in '{norm_path}': Query handlers and *Queries classes must be strictly read-only. "
                        "Move mutations into a dedicated command handler."
                    )
            if (
                cfg.get("enforce_time_provider", True)
                and ("/Domain/" in f"/{norm_path}" or ".Domain/" in norm_path)
                and re.search(r"\bDateTime(?:Offset)?\.(?:Utc)?Now\b", uncommented)
            ):
                violations.append(
                    f"Determinism Violation in '{norm_path}': Avoid DateTime.Now/UtcNow directly in Domain code. "
                    "Inject TimeProvider for deterministic unit and BDD time-window testing."
                )
        else:
            violations.extend(audit_test_smells(norm_path, code))

    elif norm_path.endswith((".ts", ".tsx")) and not norm_path.endswith(".d.ts"):
        if require_tree_sitter and not HAS_TREE_SITTER:
            violations.append(
                "AST Engine Unavailable: tree-sitter / tree-sitter-typescript is not installed in the active Python environment."
            )
            return {
                "target_path": norm_path,
                "passed": False,
                "violation_count": len(violations),
                "violations": violations,
                "top_level_types": top_level_types,
            }
        ts_banned = (
            banned_imports
            if banned_imports is not None
            else list(cfg.get("banned_typescript_imports", DEFAULT_TS_BANNED_IMPORTS))
        )
        analysis = AST_ENGINE.parse_typescript(code, is_tsx=norm_path.endswith(".tsx"))

        if analysis.has_parse_errors:
            violations.append(f"Syntax Error: TypeScript parser reported syntax errors in '{norm_path}'.")

        for imp in analysis.imports:
            for banned in ts_banned:
                if imp == banned or imp.startswith(f"{banned}/"):
                    violations.append(
                        f"Banned Import Violation in '{norm_path}': '{imp}' is forbidden."
                    )

        top_types = [t for t in analysis.types if t.is_top_level]
        top_level_types = [{"kind": t.kind, "name": t.name, "line": t.line} for t in top_types]
        if not is_test_or_migration and max_ts_types > 0 and len(top_types) > max_ts_types:
            names = ", ".join(f"{t.kind} {t.name}" for t in top_types)
            violations.append(
                f"Modularity Violation in '{norm_path}': Found {len(top_types)} top-level type declarations ({names}). "
                f"Keep TypeScript modules focused (<= {max_ts_types} top-level types per file)."
            )
        elif is_test_or_migration:
            violations.extend(audit_test_smells(norm_path, code))

    return {
        "target_path": norm_path,
        "passed": len(violations) == 0,
        "violation_count": len(violations),
        "violations": violations,
        "top_level_types": top_level_types,
    }
