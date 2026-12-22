#!/usr/bin/env python3
"""Golden RAG Retrieval Evaluation Suite (`recall@5 >= 0.90`, 0 LLM tokens, <1s).

Prevents silent retrieval regressions when modifying chunking, FTS5 tokenization,
TF-IDF weights, or Living Memory priority boosts.
"""

from __future__ import annotations

import sys
import tempfile
import unittest
from pathlib import Path

KIT_ROOT = Path(__file__).resolve().parents[2]
MCP_DIR = KIT_ROOT / "ai-automations" / "mcp"
if str(MCP_DIR) not in sys.path:
    sys.path.insert(0, str(MCP_DIR))

from hybrid_rag_mcp import HybridRagEngine  # noqa: E402


class TestGoldenRagRetrievalEval(unittest.TestCase):
    def test_golden_queries_achieve_recall_at_5_above_90_percent(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            repo = Path(tmp)
            (repo / "docs" / "adr").mkdir(parents=True)
            (repo / "docs" / "decisions").mkdir(parents=True)
            (repo / "src" / "Billing.Domain").mkdir(parents=True)
            (repo / "src" / "Billing.Api" / "Controllers").mkdir(parents=True)
            (repo / "tests" / "Billing.BDD.Tests").mkdir(parents=True)

            (repo / "docs" / "PRD.md").write_text(
                "## F01 Invoice Currency Rounding\nAll invoice totals must use decimal AwayFromZero rounding.\n\n"
                "## F02 Tenant Isolation\nEvery query filters strictly by authenticated TenantId claim and returns 404 cross-tenant.\n\n"
                "## F03 Rate Limiting\nPublic endpoints enforce 120 requests per minute sliding window rate limit.\n",
                encoding="utf-8",
            )
            (repo / "docs" / "adr" / "0001-cqrs.md").write_text(
                "# ADR-0001: CQRS Read Write Segregation\nRead queries use IReadDbContext with AsNoTracking; commands use IWriteDbContext.\n",
                encoding="utf-8",
            )
            (repo / "docs" / "decisions" / "ai-pin-time-provider.md").write_text(
                "# AI-PIN: TimeProvider\n- **Status**: Active\n- **Recorded**: 2026-12-01\nInject TimeProvider instead of DateTime.UtcNow.\n",
                encoding="utf-8",
            )
            (repo / "docs" / "decisions" / "ai-pin-obsolete-dapper.md").write_text(
                "# AI-PIN: Legacy Dapper\n- **Status**: Superseded\nUse Dapper for queries.\n",
                encoding="utf-8",
            )
            (repo / "src" / "Billing.Domain" / "InvoiceCalculator.cs").write_text(
                "namespace Billing.Domain;\npublic sealed class InvoiceCalculator { public decimal ComputeSubtotal(decimal net) => net; }\n",
                encoding="utf-8",
            )
            (repo / "src" / "Billing.Api" / "Controllers" / "InvoicesController.cs").write_text(
                "namespace Billing.Api.Controllers;\npublic sealed class InvoicesController { public void GetInvoiceById() {} }\n",
                encoding="utf-8",
            )
            (repo / "tests" / "Billing.BDD.Tests" / "Invoices.feature").write_text(
                "Feature: Invoice Checkout\n  Scenario: Cross-tenant lookup returns 404\n    Given tenant B invoice\n",
                encoding="utf-8",
            )

            engine = HybridRagEngine(repo)
            golden = [
                ("invoice decimal AwayFromZero rounding", "all", "docs/PRD.md"),
                ("TenantId claim returns 404 cross-tenant", "prd-specification", "docs/PRD.md"),
                ("120 requests per minute sliding window rate limit", "prd-specification", "docs/PRD.md"),
                ("CQRS IReadDbContext AsNoTracking IWriteDbContext", "all", "docs/adr/0001-cqrs.md"),
                ("Inject TimeProvider instead of DateTime.UtcNow", "decision-memory", "docs/decisions/ai-pin-time-provider.md"),
                ("InvoiceCalculator ComputeSubtotal", "code-symbol", "src/Billing.Domain/InvoiceCalculator.cs"),
                ("InvoicesController GetInvoiceById", "code-symbol", "src/Billing.Api/Controllers/InvoicesController.cs"),
                ("Invoice Checkout Cross-tenant lookup returns 404", "test-spec", "tests/Billing.BDD.Tests/Invoices.feature"),
            ]

            hits_ok = 0
            for query, category, expected_path in golden:
                res = engine.search_hybrid(query, category=category, top_k=5)
                returned_paths = [h["path"] for h in res]
                self.assertNotIn("docs/decisions/ai-pin-obsolete-dapper.md", returned_paths, "Superseded pin leaked!")
                if expected_path in returned_paths:
                    hits_ok += 1

            recall_at_5 = hits_ok / len(golden)
            self.assertGreaterEqual(recall_at_5, 0.90, f"Golden RAG recall@5 regressed to {recall_at_5:.2f}")


if __name__ == "__main__":
    unittest.main()
