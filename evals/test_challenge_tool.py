import copy
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import challenge_tool as quiz
import learning_tool as tool


class ChallengeTests(unittest.TestCase):
    def setUp(self):
        self.graph = tool.load(ROOT / "assets/knowledge-graph.json")
        self.bank = tool.load(ROOT / "assets/challenge-bank.json")
        self.profile = {"schema_version": 1, "events": []}
        self.question = self.bank["questions"][0]
        self.session = quiz.start_session(copy.deepcopy(self.question), self.profile)

    def recommend(self, profile=None, bank=None, on="2026-11-28"):
        return quiz.recommend(self.graph, profile or self.profile, bank or self.bank, "pareto", on)

    def submit(self, answer="第一项是概率，第二项是额外倍率，固定顺序对应属性。"):
        quiz.change_session(self.session, "submit", answer, "2026-11-28")

    def test_bank_four_dimensions_for_four_core_nodes(self):
        questions = quiz.validate_bank(self.bank, self.graph)
        for node in ("vector", "probability", "expectation", "pareto"):
            self.assertEqual({q["dimension"] for q in questions if q["node"] == node}, set(tool.DIMENSIONS))

    def test_blank_profile_recommends_prerequisite(self):
        result = self.recommend()
        self.assertEqual((result["node"], result["question_id"]), ("vector", "vector-1"))
        self.assertNotIn("teacher", json.dumps(result))

    def test_student_output_does_not_contain_hidden_fields(self):
        view = quiz.student_view(self.session, self.profile)
        self.assertNotIn("teacher", view)
        self.assertNotIn("answer", view)
        self.assertNotIn("hint", view)
        self.assertNotIn("rubric", view)

    def test_hint_marks_assistance_before_submission(self):
        value = quiz.change_session(self.session, "hint")
        self.assertTrue(self.session["assisted"])
        self.assertEqual(value, self.question["hint"])

    def test_reveal_marks_assistance(self):
        self.assertEqual(quiz.change_session(self.session, "reveal"), self.question["teacher"]["answer"])
        self.assertTrue(self.session["revealed"])
        self.assertTrue(self.session["assisted"])

    def test_self_reported_exposure_can_be_marked_without_revealing(self):
        self.assertIsNone(quiz.change_session(self.session, "assist"))
        self.assertTrue(self.session["assisted"])
        self.assertFalse(self.session["revealed"])

    def test_grade_requires_submission(self):
        with self.assertRaisesRegex(ValueError, "actual answer"):
            quiz.grade(self.session, self.profile, self.graph, 2, "具体反馈")

    def test_blank_answer_rejected(self):
        with self.assertRaises(ValueError):
            self.submit(" ")
        self.assertEqual(self.session["status"], "open")

    def test_submission_is_fixed(self):
        self.submit()
        for action in ("submit", "hint", "reveal", "skip", "exit"):
            with self.subTest(action=action), self.assertRaisesRegex(ValueError, "no longer open"):
                quiz.change_session(self.session, action, "new answer", "2026-11-28")

    def test_hint_restricts_score(self):
        quiz.change_session(self.session, "hint")
        self.submit()
        with self.assertRaisesRegex(ValueError, "assisted score"):
            quiz.grade(self.session, self.profile, self.graph, 2, "内容正确但使用提示")
        p = quiz.grade(self.session, self.profile, self.graph, 1, "在提示下说明了分量含义")
        self.assertTrue(p["events"][0]["assisted"])

    def test_grade_copies_actual_answer_and_prevents_duplicate(self):
        self.submit()
        p = quiz.grade(self.session, self.profile, self.graph, 2, "独立说明两个分量和顺序")
        self.assertEqual(p["events"][0]["answer"], self.session["answer"])
        self.assertEqual(quiz.student_view(self.session, p)["status"], "graded")
        with self.assertRaisesRegex(ValueError, "already graded"):
            quiz.grade(self.session, p, self.graph, 2, "重复评分")

    def test_recommend_after_grade_moves_to_unassessed_dimension(self):
        self.submit()
        p = quiz.grade(self.session, self.profile, self.graph, 2, "正确说明分量")
        self.assertEqual(self.recommend(p)["question_id"], "vector-2")

    def test_due_review_prioritised(self):
        self.submit()
        p = quiz.grade(self.session, self.profile, self.graph, 2, "正确说明分量")
        result = self.recommend(p, on="2026-11-29")
        self.assertEqual((result["reason"], result["question_id"]), ("due_review", "vector-4"))

    def test_repeat_is_assisted_and_missing_fresh_question_is_explicit(self):
        self.submit()
        p = quiz.grade(self.session, self.profile, self.graph, 1, "尚未解释顺序")
        self.assertTrue(quiz.start_session(self.question, p)["assisted"])
        self.assertEqual(self.recommend(p)["action"], "generate_question")

    def test_skip_and_exit_do_not_create_scores(self):
        for action in ("skip", "exit"):
            s = quiz.start_session(self.question, self.profile)
            quiz.change_session(s, action)
            with self.assertRaises(ValueError):
                quiz.grade(s, self.profile, self.graph, 0, "跳过不是答错")
        self.assertEqual(self.profile["events"], [])

    def test_bank_duplicate_and_unknown_node_rejected(self):
        bank = copy.deepcopy(self.bank)
        bank["questions"].append(bank["questions"][0])
        with self.assertRaisesRegex(ValueError, "duplicate"):
            quiz.validate_bank(bank, self.graph)
        bank = copy.deepcopy(self.bank)
        bank["questions"][0]["node"] = "unknown"
        with self.assertRaisesRegex(ValueError, "unknown question node"):
            quiz.validate_bank(bank, self.graph)

    def test_future_query_rejected(self):
        self.submit()
        p = quiz.grade(self.session, self.profile, self.graph, 2, "正确说明分量")
        with self.assertRaisesRegex(ValueError, "later than query"):
            self.recommend(p, on="2026-11-27")

    def test_complete_for_now_requires_target_and_ancestors(self):
        p = copy.deepcopy(self.profile)
        for node in ("vector", "pareto"):
            for dimension in tool.DIMENSIONS:
                p["events"].append({"id": f"{node}-{dimension}", "node": node,
                    "dimension": dimension, "score": 2, "assisted": False, "on": "2026-11-28",
                    "prompt": "测试题", "answer": "测试作答", "feedback": "测试反馈"})
        self.assertEqual(self.recommend(p)["action"], "complete_for_now")

    def test_cli_full_roundtrip_and_duplicate_grade_no_mutation(self):
        with tempfile.TemporaryDirectory() as folder:
            folder = Path(folder)
            profile, session = folder / "profile.json", folder / "session.json"
            tool.save(profile, self.profile, create=True)
            answer, feedback = folder / "answer.txt", folder / "feedback.txt"
            answer.write_text("两个属性按固定顺序组成有序向量", encoding="utf-8")
            feedback.write_text("正确说明有序对应，但应明确两个分量的含义", encoding="utf-8")
            common = ["--graph", str(ROOT / "assets/knowledge-graph.json"),
                      "--profile", str(profile), "--session", str(session)]

            def call(command, *args, code=0):
                result = subprocess.run([sys.executable, "-S", "-X", "utf8",
                    str(ROOT / "scripts/challenge_tool.py"), command, *common, *args],
                    capture_output=True, encoding="utf-8")
                self.assertEqual(result.returncode, code, result.stderr)
                return json.loads(result.stdout) if code == 0 else None

            view = call("start", "--bank", str(ROOT / "assets/challenge-bank.json"), "--question", "vector-1")
            self.assertNotIn("teacher", view)
            call("teacher", code=2)
            call("submit", "--answer-file", str(answer), "--on", "2026-11-28")
            self.assertTrue(call("teacher")["teacher_only"])
            graded = call("grade", "--score", "1", "--feedback-file", str(feedback))
            self.assertEqual(graded["status"], "graded")
            before = profile.read_bytes()
            call("grade", "--score", "1", "--feedback-file", str(feedback), code=2)
            self.assertEqual(profile.read_bytes(), before)
            call("submit", "--answer-file", str(answer), "--on", "2026-11-28", code=2)

    def test_saved_profile_restored_across_processes_and_reviewed(self):
        with tempfile.TemporaryDirectory() as folder:
            folder = Path(folder)
            profile = folder / "profile.json"
            session = folder / "session.json"
            answer = folder / "answer.txt"
            feedback = folder / "feedback.txt"
            graph = ROOT / "assets/knowledge-graph.json"
            bank = ROOT / "assets/challenge-bank.json"
            answer.write_text("概率和额外倍率组成有序向量", encoding="utf-8")
            feedback.write_text("指出了分量和顺序", encoding="utf-8")

            def run(script, *args):
                result = subprocess.run([sys.executable, "-S", "-X", "utf8", str(ROOT / "scripts" / script),
                                         *map(str, args)], capture_output=True, encoding="utf-8")
                self.assertEqual(result.returncode, 0, result.stderr)
                return json.loads(result.stdout)

            run("learning_tool.py", "init", "--out", profile)
            common = ["--graph", graph, "--profile", profile, "--session", session]
            run("challenge_tool.py", "start", *common, "--bank", bank, "--question", "vector-1")
            run("challenge_tool.py", "submit", *common, "--answer-file", answer, "--on", "2026-11-28")
            result = run("challenge_tool.py", "grade", *common, "--score", "2", "--feedback-file", feedback)
            self.assertEqual(result["mastery"]["scores"]["recall"], 2)
            loaded = run("challenge_tool.py", "show", *common)
            self.assertEqual(loaded["status"], "graded")
            self.assertEqual(loaded["your_answer"], answer.read_text(encoding="utf-8"))
            due = run("learning_tool.py", "due", "--profile", profile, "--on", "2026-11-29")
            self.assertEqual((due[0]["node"], due[0]["next_review"]), ("vector", "2026-11-29"))
            recommendation = run("challenge_tool.py", "recommend", "--graph", graph, "--profile", profile,
                                 "--bank", bank, "--target", "pareto", "--on", "2026-11-29")
            self.assertEqual((recommendation["reason"], recommendation["question_id"]), ("due_review", "vector-4"))


if __name__ == "__main__":
    unittest.main()
