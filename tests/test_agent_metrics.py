"""Agent-facing request latency and scanner coverage, without content or ids (CP14-07).

The agent HTTP API and the MCP server count every request by operation and
outcome and keep a latency histogram; the scanner's reports fold into a
coverage summary (stores scanned, checks run, last run). None of it carries
memory text, memory ids, agent ids, credentials, file names or finding text.
"""

from __future__ import annotations

import json
import os
import tempfile
import threading
import unittest
import urllib.error
import urllib.request

from memorygovfabric import MemoryFabric
from memorygovfabric.adapters.mcp import McpServer
from memorygovfabric.agent_api import (AgentApi, build_agent_server, encode_credential,
                                       load_agents, register_all)
from memorygovfabric.observability.metrics import (RequestLatency, render_scanner_coverage,
                                                   scanner_coverage)
from memorygovfabric.scanner import fixtures, open_adapter, scan
from memorygovfabric.sdk import agent, operator
from memorygovfabric.service import MemoryService

SECRET_TEXT = "E01 at coastal sites: swap the pilot cable."
KEY_A = "aa" * 32


class TheRecorder(unittest.TestCase):
    def test_counts_buckets_and_folds_unknown_operations(self) -> None:
        lat = RequestLatency("agent_api", ("recall",), buckets=(0.1, 1.0))
        lat.record("recall", "ok", 0.05)
        lat.record("recall", "ok", 0.5)
        lat.record("recall", "refused", 2.0)
        lat.record("drop table memories", "weird", 0.01)
        snap = lat.snapshot()
        self.assertEqual(snap["latency"]["recall"]["count"], 3)
        self.assertEqual(snap["latency"]["recall"]["buckets"], {"0.1": 1, "1.0": 2})
        self.assertEqual(snap["latency"]["recall"]["max_seconds"], 2.0)
        self.assertEqual({(r["op"], r["outcome"]) for r in snap["requests"]},
                         {("recall", "ok"), ("recall", "refused"), ("unknown", "error")})
        text = lat.render()
        self.assertIn('mf_agent_request_seconds_bucket{surface="agent_api",op="recall",le="+Inf"} 3',
                      text)
        self.assertIn('mf_agent_requests_total{surface="agent_api",op="unknown",outcome="error"} 1',
                      text)
        self.assertNotIn("drop table", text)


class TheAgentApi(unittest.TestCase):
    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        agents_file = os.path.join(tmp.name, "agents")
        with open(agents_file, "w") as fh:
            fh.write(f"ag_a:tn_acme:{KEY_A}\n")
        self.fabric = MemoryFabric(":memory:")
        self.addCleanup(self.fabric.close)
        writer = agent(self.fabric, "ag_seed", "tn_acme")
        self.mid = writer.remember(SECRET_TEXT)
        operator(self.fabric, "op").validate(self.mid)
        operator(self.fabric, "op").share(self.mid, "team")
        self.service = MemoryService(fabric=self.fabric)
        register_all(self.service, load_agents(agents_file))
        self.api = AgentApi(self.service)
        self.server = build_agent_server(self.api, port=0)
        self.port = self.server.server_address[1]
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        self.addCleanup(self.server.server_close)
        self.addCleanup(self.server.shutdown)
        self.bearer = encode_credential(self.service.issue("ag_a", ttl_seconds=600))

    def post(self, op: str, body: dict, bearer: str | None) -> int:
        h = {"Content-Type": "application/json"}
        if bearer:
            h["Authorization"] = f"Bearer {bearer}"
        req = urllib.request.Request(f"http://127.0.0.1:{self.port}/v1/{op}",
                                     data=json.dumps(body).encode(), headers=h, method="POST")
        try:
            with urllib.request.urlopen(req, timeout=10) as res:
                return res.status
        except urllib.error.HTTPError as exc:
            return exc.code

    def test_requests_are_counted_by_operation_and_outcome(self) -> None:
        self.assertEqual(self.post("recall", {"query": "pilot cable coastal"}, self.bearer), 200)
        self.assertEqual(self.post("recall", {"query": "pilot"}, None), 401)
        snap = self.api.latency.snapshot()
        counts = {(r["op"], r["outcome"]): r["count"] for r in snap["requests"]}
        self.assertEqual(counts[("recall", "ok")], 1)
        self.assertEqual(counts[("recall", "refused")], 1)
        self.assertEqual(snap["latency"]["recall"]["count"], 2)

    def test_the_metrics_route_serves_text_without_content_or_ids(self) -> None:
        self.post("recall", {"query": "pilot cable coastal"}, self.bearer)
        with urllib.request.urlopen(f"http://127.0.0.1:{self.port}/v1/metrics",
                                    timeout=10) as res:
            self.assertEqual(res.status, 200)
            self.assertTrue(res.headers["Content-Type"].startswith("text/plain"))
            text = res.read().decode()
        self.assertIn('mf_agent_requests_total{surface="agent_api",op="recall",outcome="ok"} 1',
                      text)
        for leak in (self.mid, "ag_a", "tn_acme", "pilot", KEY_A, self.bearer):
            self.assertNotIn(leak, text)


class TheMcpServer(unittest.TestCase):
    def test_tool_calls_are_counted_without_arguments(self) -> None:
        fabric = MemoryFabric(":memory:")
        self.addCleanup(fabric.close)
        mid = agent(fabric, "ag_writer").remember(SECRET_TEXT)
        operator(fabric, "op").validate(mid)
        operator(fabric, "op").share(mid, "team")
        server = McpServer(agent(fabric, "ag_mcp"), fabric)
        server.call("recall", {"query": "pilot cable coastal"})
        server.call("recall", {"query": "pilot", "k": 99})
        snap = server.latency.snapshot()
        counts = {(r["op"], r["outcome"]): r["count"] for r in snap["requests"]}
        self.assertEqual(counts, {("recall", "ok"): 1, ("recall", "refused"): 1})
        text = server.latency.render()
        for leak in (mid, "ag_mcp", "pilot"):
            self.assertNotIn(leak, text)


class TheTypedMcpServer(unittest.TestCase):
    def test_tool_calls_are_counted_including_schema_refusals(self) -> None:
        from memorygovfabric.mcp.tools import MemoryTools
        from memorygovfabric.mcp.wire import Context, McpError

        fabric = MemoryFabric(":memory:")
        self.addCleanup(fabric.close)
        tools = MemoryTools(fabric, "ag_mcp")
        ctx = Context(version="2025-06-18")
        tools._tools_call({"name": "memory_recall", "arguments": {"query": "pilot cable"}}, ctx)
        with self.assertRaises(McpError):
            tools._tools_call({"name": "memory_recall", "arguments": {}}, ctx)
        snap = tools.latency.snapshot()
        self.assertEqual({(r["op"], r["outcome"]): r["count"] for r in snap["requests"]},
                         {("memory_recall", "ok"): 1, ("memory_recall", "refused"): 1})
        self.assertNotIn("pilot", tools.latency.render())


class TheScannerCoverage(unittest.TestCase):
    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.paths = fixtures.write(tmp.name)
        with open(self.paths["mapping"]) as fh:
            self.mapping = json.load(fh)

    def test_stores_checks_and_last_run(self) -> None:
        mapped = scan(open_adapter("jsonl", self.paths["jsonl"], mapping=self.mapping),
                      now_ms=1_000_000)
        unmapped = scan(open_adapter("jsonl", self.paths["jsonl"]), now_ms=2_000_000)
        c = scanner_coverage([mapped, unmapped.to_json()])
        self.assertEqual(c["scans"], 2)
        self.assertEqual(c["stores_scanned"], 1)
        self.assertEqual(c["scans_by_status"], {"complete": 1, "failed": 1})
        self.assertEqual(c["records_read"], mapped.completeness["records_read"])
        self.assertEqual(c["last_scan_ms"], 2_000_000)
        sec = c["checks"]["MF-SEC-001"]
        self.assertEqual(sec["ran"], 1)
        self.assertEqual(sec["ran"] + sec["not_applicable"] + sec["not_run"], 2)
        self.assertNotIn("MF-COV-001", c["checks"])
        self.assertGreater(sum(c["findings_by_kind"].values()), 0)

    def test_the_export_names_no_file_record_or_finding_text(self) -> None:
        report = scan(open_adapter("jsonl", self.paths["jsonl"], mapping=self.mapping))
        text = json.dumps(scanner_coverage([report])) + render_scanner_coverage(
            scanner_coverage([report]))
        self.assertNotIn("memories.jsonl", text)
        for f in report.findings[:20]:
            self.assertNotIn(f["id"], text)
            self.assertNotIn(f["summary"], text)
            for e in f["evidence"]:
                record = e.get("record")
                if isinstance(record, dict) and record.get("external_id"):
                    self.assertNotIn(f'"{record["external_id"]}"', text)
        self.assertIn("mf_scanner_stores_scanned 1", text)

    def test_no_reports_is_an_empty_summary(self) -> None:
        c = scanner_coverage([])
        self.assertEqual((c["scans"], c["stores_scanned"], c["last_scan_ms"]), (0, 0, None))
        self.assertNotIn("mf_scanner_last_scan_seconds", render_scanner_coverage(c))


if __name__ == "__main__":
    unittest.main()
