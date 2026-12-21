"""Memory gates and document selection with real local controller stores."""
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "skills/dv-agent/scripts"))
from helpers import temp_dir
from memory_manager import context, handle, ready
from project_store import Controller


class MemoryTests(unittest.TestCase):
    def setUp(self):
        temp = temp_dir()
        self.root = Path(temp.__enter__())
        self.addCleanup(temp.__exit__)
        opened = Controller(self.root).open(init={"data_dir": str(self.root / "data")})
        self.c = opened.__enter__()
        self.addCleanup(opened.__exit__, None, None, None)
        self.log = self.root / "trace.log"
        self.log.write_text("triggered")
        self.spec = dict(id="spec", kind="kb", location="kb:protocol",
                         version="1", sections=["DMA"])
        self.proposal = dict(summary="stall", actor="worker", module="dma", kind="failure",
                             source="trace", evidence=["trace.log:1"], versions={"rtl": "a"})
        self.review = dict(actor="reviewer", evidence=["trace.log"], reason="checked")

    def call(self, action, **data):
        with self.c.db:
            return handle(self.c, action, data)

    def test_sources(self):
        self.assertFalse(ready(self.c, []))
        self.call("source", **self.spec)
        self.assertTrue(ready(self.c, []))
        self.assertFalse(ready(self.c, ["other"]))
        local = dict(self.spec, kind="local", id="manual", location="trace.log")
        self.call("source", **local)
        self.log.write_text("updated")
        self.assertFalse(ready(self.c, ["manual"]))
        self.assertTrue(self.call("source", **local)["conflict"])
        self.assertFalse(ready(self.c, []))
        self.assertTrue(ready(self.c, ["spec"]))
        self.call("source", **local, confirmed=True, actor="user", reason="errata")
        self.assertTrue(ready(self.c, ["manual"]))
        self.assertEqual(len(self.call("sources", id="manual")["versions"]), 3)
        self.log.unlink()
        self.assertFalse(ready(self.c, ["manual"]))

    def test_review_and_scope(self):
        key = self.call("propose", **self.proposal)["id"]
        self.assertTrue(self.call("propose", **self.proposal)["duplicate"])
        for kwargs in [dict(actor="worker"), dict(evidence=["invalid"]),
                       dict(versions={"rtl": "b"}), dict(evidence=["trace.log:2"])]:
            with self.assertRaises(ValueError):
                self.call("verify", id=key, **dict(self.review, **kwargs))
        self.call("verify", id=key, **self.review)
        spec = dict(skill="dv-debug", module="dma")
        self.assertEqual(context(self.c, spec)["memories"][0]["state"], "verified")
        for kwargs in [dict(module="cpu"), dict(skill="dv-checker"), dict(independent=True),
                       dict(versions={"rtl": "b"})]:
            self.assertFalse(context(self.c, dict(spec, **kwargs))["memories"])
        self.log.write_text("changed")
        self.assertFalse(self.call("search")["memories"])
        self.assertTrue(self.call("search", include_history=True)["memories"][0]["stale"])

    def test_arbitration(self):
        first, second = [self.call("propose", **dict(self.proposal, claim="cause", summary=s))
                         for s in ("A", "B")]
        self.assertEqual(second["state"], "disputed")
        with self.assertRaises(ValueError):
            self.call("verify", id=first["id"], confirmed=True, **self.review)
        with self.assertRaises(ValueError):
            self.call("invalidate", id=second["id"], **self.review)
        self.call("invalidate", id=second["id"], confirmed=True, **self.review)
        self.call("verify", id=first["id"], confirmed=True, **self.review)
        events = self.call("history", id=first["id"])["history"]
        self.assertEqual([e["action"] for e in events], ["propose", "dispute", "verify"])

    def test_document_update_and_share(self):
        self.call("source", **self.spec)
        key = self.call("propose", **dict(self.proposal, evidence=["spec#DMA"]))["id"]
        self.call("verify", id=key, **self.review)
        with self.assertRaises(ValueError):
            self.call("share", id=key, actor="user")
        result = self.call("share", id=key, actor="user", confirmed=True)
        self.assertEqual(self.call("search", **result)["memories"][0]["state"], "external_hint")
        result["snapshot"]["summary"] = "edited"
        with self.assertRaises(ValueError):
            self.call("search", **result)
        self.call("source", **dict(self.spec, version="2"))
        self.assertFalse(self.call("search")["memories"])

    def test_import_and_budget(self):
        path = ".dv-agent/evidence/DMA/repro.md"
        file = self.root / path
        file.parent.mkdir(parents=True)
        file.write_text("# repro")
        imported = self.call("import", paths=[path])["imported"]
        self.assertEqual(self.call("import", paths=[path])["duplicates"], imported)
        self.c.limits = lambda: {"context_tokens": 40}
        snapshot = context(self.c, {})
        self.assertTrue(snapshot["truncated"])
        self.assertLessEqual(snapshot["estimated_tokens"], 40)
