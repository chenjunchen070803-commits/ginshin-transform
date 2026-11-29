"""Deterministic invariants; model teaching quality is assessed separately."""
import importlib.util
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location("learning_tool", ROOT / "scripts/learning_tool.py")
tool = importlib.util.module_from_spec(spec)
spec.loader.exec_module(tool)


def event(identifier="e1", on="2026-11-28", dimension="transfer", score=2, assisted=False,
          node="vector"):
    return {"id": identifier, "node": node, "dimension": dimension, "score": score,
            "assisted": assisted, "on": on, "prompt": "解释这道题", "answer": "真实作答样例",
            "feedback": "仅为测试数据，不是真实学习记录"}


def profile(*events):
    return {"schema_version": 1, "events": list(events)}


class LearningTests(unittest.TestCase):
    def setUp(self):
        self.graph = tool.load(ROOT / "assets/knowledge-graph.json")

    def test_empty_is_not_zero_or_mastered(self):
        state = tool.mastery(profile(), "vector")
        self.assertIsNone(state["total"])
        self.assertEqual(state["status"], "unassessed")
        self.assertTrue(all(value is None for value in state["scores"].values()))

    def test_partial_score_not_full_total(self):
        self.assertIsNone(tool.mastery(profile(event()), "vector")["total"])

    def test_mastery_needs_all_four_dimensions(self):
        p = profile(*(event(str(i), dimension=d) for i, d in enumerate(tool.DIMENSIONS)))
        self.assertEqual(tool.mastery(p, "vector")["total"], 8)
        self.assertEqual(tool.mastery(p, "vector")["status"], "mastered")
        p["events"].append(event("fail", score=0))
        self.assertEqual(tool.mastery(p, "vector")["status"], "developing")

    def test_assisted_cannot_be_independent_pass(self):
        with self.assertRaisesRegex(ValueError, "assisted score"):
            tool.validate_profile(profile(event(assisted=True)))

    def test_bad_scores(self):
        for score in (True, 1.5, -1, 4, "2"):
            with self.subTest(score=score), self.assertRaises(ValueError):
                tool.validate_profile(profile(event(score=score)))

    def test_empty_answer_is_rejected(self):
        e = event()
        e["answer"] = " "
        with self.assertRaises(ValueError):
            tool.validate_profile(profile(e))

    def test_duplicate_event_rejected(self):
        with self.assertRaisesRegex(ValueError, "duplicate event"):
            tool.validate_profile(profile(event(), event()))

    def test_chronology_rejected(self):
        with self.assertRaisesRegex(ValueError, "chronological"):
            tool.validate_profile(profile(event(), event("e2", on="2026-11-27")))

    def test_bad_date(self):
        for value in ("2026-02-30", "20261128", "2026-11-28T00:00:00"):
            with self.subTest(value=value), self.assertRaises(ValueError):
                tool.validate_profile(profile(event(on=value)))

    def test_unknown_node_rejected(self):
        with self.assertRaisesRegex(ValueError, "unknown node"):
            tool.validate_profile(profile(event(node="missing")), self.graph)

    def test_prerequisite_cycle_rejected(self):
        self.graph["edges"].append({"source": "expectation", "target": "probability",
                                     "type": "prerequisite", "reason": "cycle test"})
        with self.assertRaisesRegex(ValueError, "cycle"):
            tool.validate_graph(self.graph)

    def test_non_prerequisite_cycle_does_not_block(self):
        tool.validate_graph(self.graph)
        result = tool.plan(self.graph, profile(), "pareto")
        self.assertEqual(result["order"], ["vector", "pareto"])
        self.assertEqual(result["ready"], ["vector"])
        self.assertEqual(result["blocked"]["pareto"], [{"node": "vector", "status": "unassessed"}])

    def test_mastered_parent_unblocks_target(self):
        p = profile(*(event(str(i), dimension=d) for i, d in enumerate(tool.DIMENSIONS)))
        self.assertEqual(tool.plan(self.graph, p, "pareto")["ready"], ["pareto"])

    def test_dangling_edge(self):
        self.graph["edges"][0]["source"] = "missing"
        with self.assertRaisesRegex(ValueError, "dangling"):
            tool.validate_graph(self.graph)

    def test_initial_review_next_day(self):
        self.assertEqual(tool.review_state(profile(event()), "vector")["next_review"], "2026-11-29")

    def test_same_day_pass_does_not_advance(self):
        p = profile(event(), event("e2"))
        self.assertEqual(tool.review_state(p, "vector")["stage"], 0)

    def test_due_transfer_advances_once(self):
        p = profile(event(), event("e2", on="2026-11-29"), event("e3", on="2026-11-29"))
        result = tool.review_state(p, "vector")
        self.assertEqual(result["stage"], 1)
        self.assertEqual(result["next_review"], "2026-12-02")

    def test_other_dimension_does_not_advance(self):
        p = profile(event(), event("e2", on="2026-11-29", dimension="recall"))
        self.assertEqual(tool.review_state(p, "vector")["next_review"], "2026-11-29")

    def test_failure_resets_schedule(self):
        p = profile(event(), event("e2", on="2026-11-29"),
                    event("e3", on="2026-11-30", score=1, assisted=True))
        self.assertEqual(tool.review_state(p, "vector"),
                         {"stage": 0, "interval_days": 1, "next_review": "2026-12-01"})

    def test_overdue_advance_and_interval_cap(self):
        p = profile(event())
        on = tool.day("2026-11-29")
        for i in range(9):
            p["events"].append(event(f"extra{i}", on=on.isoformat()))
            state = tool.review_state(p, "vector")
            on = tool.day(state["next_review"]) + tool.timedelta(days=2)
        self.assertEqual(state["interval_days"], 30)

    def test_due_and_future_dates(self):
        p = profile(event())
        self.assertEqual(tool.due_reviews(p, "2026-11-28"), [])
        self.assertEqual(tool.due_reviews(p, "2026-11-29")[0]["node"], "vector")
        with self.assertRaisesRegex(ValueError, "later than query"):
            tool.due_reviews(p, "2026-11-27")

    def test_atomic_save_and_exclusive_create(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "profile.json"
            tool.save(path, profile(), create=True)
            with self.assertRaises(FileExistsError):
                tool.save(path, profile(event()), create=True)
            self.assertEqual(tool.load(path), profile())
            tool.save(path, profile(event()))
            self.assertEqual(tool.load(path), profile(event()))
            self.assertEqual([p.name for p in Path(folder).iterdir()], ["profile.json"])

    def test_cli_rejects_invalid_record_without_mutation(self):
        with tempfile.TemporaryDirectory() as folder:
            path, ev = Path(folder) / "profile.json", Path(folder) / "event.json"
            tool.save(path, profile(), create=True)
            before = path.read_bytes()
            tool.save(ev, event(score=3, assisted=True), create=True)
            result = subprocess.run([sys.executable, "-S", str(ROOT / "scripts/learning_tool.py"),
                                     "record", "--graph", str(ROOT / "assets/knowledge-graph.json"),
                                     "--profile", str(path), "--event", str(ev)], capture_output=True)
            self.assertEqual(result.returncode, 2)
            self.assertEqual(path.read_bytes(), before)

    def test_cli_record_roundtrip(self):
        with tempfile.TemporaryDirectory() as folder:
            path, ev = Path(folder) / "profile.json", Path(folder) / "event.json"
            tool.save(path, profile(), create=True)
            tool.save(ev, event(), create=True)
            result = subprocess.run([sys.executable, "-S", str(ROOT / "scripts/learning_tool.py"),
                                     "record", "--graph", str(ROOT / "assets/knowledge-graph.json"),
                                     "--profile", str(path), "--event", str(ev)], capture_output=True)
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertEqual(tool.load(path)["events"], [event()])


if __name__ == "__main__":
    unittest.main()
