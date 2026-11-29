"""Single-question sessions and evidence-based recommendations, using only stdlib."""
import argparse
import json
from pathlib import Path
from uuid import uuid4

from learning_tool import (DIMENSIONS, day, due_reviews, load, mastery, nonempty,
                           plan, require, review_state, save, validate_profile)


def validate_bank(bank, graph):
    require(isinstance(bank, dict) and type(bank.get("schema_version")) is int
            and bank["schema_version"] == 1, "unsupported bank schema")
    questions = bank.get("questions")
    require(isinstance(questions, list) and questions, "questions must be a nonempty list")
    nodes = {n["id"] for n in graph["nodes"]}
    ids = set()
    for q in questions:
        require(isinstance(q, dict), "question must be an object")
        for key in ("id", "node", "dimension", "prompt", "hint"):
            require(nonempty(q.get(key)), f"question {key} required")
        require(q["id"] not in ids, "duplicate question id")
        ids.add(q["id"])
        require(q["node"] in nodes, "unknown question node")
        require(q["dimension"] in DIMENSIONS, "unknown question dimension")
        teacher = q.get("teacher")
        require(isinstance(teacher, dict) and all(nonempty(teacher.get(k))
                for k in ("answer", "rubric")), "teacher answer and rubric required")
    return questions


def recommend(graph, profile, bank, target, on):
    route = plan(graph, profile, target)
    questions = validate_bank(bank, graph)
    reviews = [r for r in due_reviews(profile, on) if r["node"] in route["order"]]
    candidates = []
    for row in reviews:
        candidates.append((row["node"], "transfer", "due_review"))
    for node in route["ready"]:
        scores = route["states"][node]["scores"]
        # Diagnose observed weaknesses before unassessed dimensions.
        dimensions = sorted(DIMENSIONS, key=lambda d: (
            0 if scores[d] is not None and scores[d] < 2 else 1,
            DIMENSIONS.index(d)))
        candidates.extend((node, d, "diagnose" if scores[d] is None else "strengthen")
                          for d in dimensions if scores[d] is None or scores[d] < 2)
    if not candidates:
        return {"action": "complete_for_now", "target": target,
                "message": "目标及前置当前达标且无到期复习，不代表永久掌握。"}
    # Do not bypass the highest-priority need just because its bank is empty.
    node, dimension, reason = candidates[0]
    used = {e.get("question_id") for e in profile["events"]}
    fresh = next((q for q in questions if q["node"] == node and
                  q["dimension"] == dimension and q["id"] not in used), None)
    result = {"action": "ask" if fresh else "generate_question", "node": node,
              "dimension": dimension, "reason": reason,
              "objective": next(n["objective"] for n in graph["nodes"] if n["id"] == node)}
    if fresh:
        result["question_id"] = fresh["id"]
    else:
        result["message"] = "无匹配的新题；请按目标生成并核对新题，不要把题库耗尽算作达标。"
    return result


def start_session(question, profile):
    repeated = any(e.get("question_id") == question["id"] for e in profile["events"])
    return {"schema_version": 1, "id": str(uuid4()), "question": question,
            "status": "open", "assisted": repeated, "revealed": False,
            "answer": None, "on": None}


def validate_session(session, graph):
    require(isinstance(session, dict) and type(session.get("schema_version")) is int
            and session["schema_version"] == 1, "unsupported session schema")
    require(nonempty(session.get("id")), "session id required")
    validate_bank({"schema_version": 1, "questions": [session.get("question")]}, graph)
    require(session.get("status") in ("open", "submitted", "skipped", "exited"), "invalid session status")
    require(type(session.get("assisted")) is bool and type(session.get("revealed")) is bool,
            "session flags must be boolean")
    require(not session["revealed"] or session["assisted"], "revealed answer requires assistance flag")
    if session["status"] == "submitted":
        require(nonempty(session.get("answer")), "submitted answer required")
        day(session.get("on"))
    else:
        require(session.get("answer") is None and session.get("on") is None, "unexpected answer")


def recorded(session, profile):
    return next((e for e in profile["events"] if e["id"] == session["id"]), None)


def student_view(session, profile):
    q = session["question"]
    event = recorded(session, profile)
    result = {"session_id": session["id"], "question_id": q["id"],
              "status": "graded" if event else session["status"],
              "prompt": q["prompt"], "dimension": q["dimension"],
              "assisted": session["assisted"]}
    if session["status"] == "submitted":
        result["your_answer"] = session["answer"]
    if event:
        result.update(score=event["score"], feedback=event["feedback"],
                      mastery=mastery(profile, q["node"]), review=review_state(profile, q["node"]))
    return result


def change_session(session, action, answer=None, on=None):
    require(session["status"] == "open", "question is no longer open")
    if action == "assist":
        session["assisted"] = True
        return None
    if action in ("hint", "reveal"):
        session["assisted"] = True
        if action == "reveal":
            session["revealed"] = True
        return session["question"]["hint"] if action == "hint" else session["question"]["teacher"]["answer"]
    if action == "submit":
        require(nonempty(answer), "answer file must not be empty")
        day(on)
        session.update(status="submitted", answer=answer, on=on)
    else:
        require(action in ("skip", "exit"), "unknown action")
        session["status"] = "skipped" if action == "skip" else "exited"


def grade(session, profile, graph, score, feedback):
    validate_session(session, graph)
    validate_profile(profile, graph)
    require(session["status"] == "submitted", "submit an actual answer before grading")
    require(recorded(session, profile) is None, "session already graded")
    q = session["question"]
    event = {"id": session["id"], "question_id": q["id"], "node": q["node"],
             "dimension": q["dimension"], "prompt": q["prompt"], "answer": session["answer"],
             "on": session["on"], "score": score, "assisted": session["assisted"], "feedback": feedback}
    updated = {**profile, "events": [*profile["events"], event]}
    validate_profile(updated, graph)
    return updated


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("command", choices=("recommend", "start", "show", "hint", "reveal", "assist",
                                           "submit", "teacher", "grade", "skip", "exit"))
    parser.add_argument("--graph", required=True)
    parser.add_argument("--profile", required=True)
    parser.add_argument("--bank")
    parser.add_argument("--session")
    parser.add_argument("--question")
    parser.add_argument("--target")
    parser.add_argument("--on")
    parser.add_argument("--answer-file")
    parser.add_argument("--feedback-file")
    parser.add_argument("--score", type=int)
    args = parser.parse_args()
    try:
        graph, profile = load(args.graph), load(args.profile)
        validate_profile(profile, graph)
        if args.command in ("recommend", "start"):
            require(args.bank, "--bank required")
            bank = load(args.bank)
            questions = validate_bank(bank, graph)
            if args.command == "recommend":
                require(args.target and args.on, "--target and --on required")
                result = recommend(graph, profile, bank, args.target, args.on)
            else:
                require(args.session and args.question, "--session and --question required")
                q = next((q for q in questions if q["id"] == args.question), None)
                require(q is not None, "unknown question")
                session = start_session(q, profile)
                save(args.session, session, create=True)
                result = student_view(session, profile)
        else:
            require(args.session, "--session required")
            session = load(args.session)
            validate_session(session, graph)
            if args.command == "show":
                result = student_view(session, profile)
            elif args.command == "teacher":
                require(session["status"] == "submitted", "teacher view requires submitted answer")
                result = {"teacher_only": True, "actual_answer": session["answer"],
                          "assisted": session["assisted"], **session["question"]["teacher"]}
            elif args.command == "grade":
                require(args.score is not None and args.feedback_file, "--score and --feedback-file required")
                updated = grade(session, profile, graph, args.score,
                                Path(args.feedback_file).read_text(encoding="utf-8-sig"))
                # One write is the grading commit; the session status is derived from this event.
                save(args.profile, updated)
                result = student_view(session, updated)
            else:
                require(recorded(session, profile) is None, "session already graded")
                answer = None
                if args.command == "submit":
                    require(args.answer_file and args.on, "--answer-file and --on required")
                    answer = Path(args.answer_file).read_text(encoding="utf-8-sig")
                    require(all(day(e["on"]) <= day(args.on) for e in profile["events"]),
                            "submission date predates profile")
                extra = change_session(session, args.command, answer, args.on)
                save(args.session, session)
                result = student_view(session, profile)
                if extra is not None:
                    result[args.command] = extra
    except (ValueError, OSError) as error:
        parser.exit(2, f"error: {error}\n")
    print(json.dumps(result, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
