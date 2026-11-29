"""Offline graph and evidence bookkeeping. No model scoring or external services."""
import argparse
from datetime import date, timedelta
import json
import os
from pathlib import Path
import tempfile

DIMENSIONS = ("recall", "understanding", "application", "transfer")
INTERVALS = (1, 3, 7, 14, 30)


def require(condition, message):
    if not condition:
        raise ValueError(message)


def day(value):
    require(isinstance(value, str), "date must be YYYY-MM-DD")
    result = date.fromisoformat(value)
    require(result.isoformat() == value, "date must be YYYY-MM-DD")
    return result


def nonempty(value):
    return isinstance(value, str) and bool(value.strip())


def load(path):
    return json.loads(Path(path).read_text(encoding="utf-8-sig"))


def validate_graph(graph):
    require(isinstance(graph, dict), "graph must be an object")
    require(type(graph.get("schema_version")) is int and graph["schema_version"] == 1,
            "unsupported graph schema_version")
    require(nonempty(graph.get("id")), "graph id required")
    nodes, edges = graph.get("nodes"), graph.get("edges")
    require(isinstance(nodes, list) and nodes, "nodes must be nonempty list")
    require(isinstance(edges, list), "edges must be list")
    ids = set()
    for node in nodes:
        require(isinstance(node, dict), "node must be an object")
        for key in ("id", "title", "discipline", "objective"):
            require(nonempty(node.get(key)), f"node {key} required")
        require(node["id"] not in ids, "duplicate node id")
        ids.add(node["id"])
    parents = {key: set() for key in ids}
    seen = set()
    for edge in edges:
        require(isinstance(edge, dict), "edge must be an object")
        source, target, kind = (edge.get(k) for k in ("source", "target", "type"))
        require(nonempty(source) and nonempty(target) and nonempty(kind), "edge fields required")
        require(source in ids and target in ids, "dangling edge")
        require(source != target, "self edge is not allowed")
        require(kind in ("prerequisite", "related", "analogy"), "unknown edge type")
        require(nonempty(edge.get("reason")), "edge reason required")
        key = (source, target, kind)
        require(key not in seen, "duplicate edge")
        seen.add(key)
        if kind == "prerequisite":
            parents[target].add(source)
    remaining, order = set(ids), []
    while remaining:
        ready = sorted(key for key in remaining if not parents[key] & remaining)
        require(ready, "prerequisite cycle")
        order.extend(ready)
        remaining.difference_update(ready)
    return parents, order


def validate_profile(profile, graph=None):
    require(isinstance(profile, dict), "profile must be an object")
    require(type(profile.get("schema_version")) is int and profile["schema_version"] == 1,
            "unsupported profile schema_version")
    events = profile.get("events")
    require(isinstance(events, list), "events must be list")
    ids, previous = set(), None
    known = None
    if graph is not None:
        validate_graph(graph)
        known = {node["id"] for node in graph["nodes"]}
    for event in events:
        require(isinstance(event, dict), "event must be an object")
        for key in ("id", "node", "dimension", "on", "prompt", "answer", "feedback"):
            require(nonempty(event.get(key)), f"event {key} required")
        require(event["id"] not in ids, "duplicate event id")
        ids.add(event["id"])
        if "question_id" in event:
            require(nonempty(event["question_id"]), "question_id must be a nonempty string")
        require(known is None or event["node"] in known, "unknown node")
        require(event["dimension"] in DIMENSIONS, "unknown dimension")
        require(type(event.get("score")) is int and 0 <= event["score"] <= 3, "score must be integer 0..3")
        require(type(event.get("assisted")) is bool, "assisted must be boolean")
        require(not event["assisted"] or event["score"] <= 1, "assisted score cannot exceed 1")
        current = day(event["on"])
        require(previous is None or current >= previous, "events must be chronological")
        previous = current
    return profile


def mastery(profile, node):
    scores = dict.fromkeys(DIMENSIONS)
    for event in profile["events"]:
        if event["node"] == node:
            scores[event["dimension"]] = event["score"]
    evaluated = sum(value is not None for value in scores.values())
    mastered = all(value is not None and value >= 2 for value in scores.values())
    return {"scores": scores, "evaluated": evaluated,
            "total": sum(scores.values()) if evaluated == 4 else None,
            "status": "mastered" if mastered else ("unassessed" if evaluated == 0 else "developing")}


def review_state(profile, node):
    stage, due = 0, None
    for event in profile["events"]:
        if event["node"] != node:
            continue
        current = day(event["on"])
        passed = event["score"] >= 2 and not event["assisted"]
        if due is None or not passed:
            stage, due = 0, current + timedelta(days=1)
        elif event["dimension"] == "transfer" and current >= due:
            stage = min(stage + 1, len(INTERVALS) - 1)
            due = current + timedelta(days=INTERVALS[stage])
    return {"stage": stage, "interval_days": INTERVALS[stage],
            "next_review": due.isoformat() if due else None}


def plan(graph, profile, target):
    parents, order = validate_graph(graph)
    validate_profile(profile, graph)
    require(target in parents, "unknown target")
    needed, pending = set(), [target]
    while pending:
        node = pending.pop()
        if node not in needed:
            needed.add(node)
            pending.extend(parents[node])
    states = {node: mastery(profile, node) for node in order if node in needed}
    ready, blocked = [], {}
    for node in order:
        if node not in needed or states[node]["status"] == "mastered":
            continue
        missing = sorted(p for p in parents[node] if states[p]["status"] != "mastered")
        if missing:
            blocked[node] = [{"node": p, "status": states[p]["status"]} for p in missing]
        else:
            ready.append(node)
    return {"target": target, "order": [n for n in order if n in needed],
            "states": states, "ready": ready, "blocked": blocked}


def due_reviews(profile, on):
    validate_profile(profile)
    today = day(on)
    require(all(day(e["on"]) <= today for e in profile["events"]),
            "profile contains events later than query date")
    rows = []
    for node in sorted({e["node"] for e in profile["events"]}):
        state = review_state(profile, node)
        if state["next_review"] <= on:
            rows.append({"node": node, **state, "mastery": mastery(profile, node)})
    return sorted(rows, key=lambda row: (row["next_review"], row["node"]))


def save(path, data, create=False):
    target = Path(path)
    content = json.dumps(data, ensure_ascii=False, indent=2) + "\n"
    if create:
        with target.open("x", encoding="utf-8") as stream:
            stream.write(content)
        return
    temp = None
    try:
        with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", dir=target.parent,
                                         prefix=".learning-", suffix=".tmp", delete=False) as stream:
            temp = stream.name
            stream.write(content)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temp, target)
    finally:
        if temp is not None and os.path.exists(temp):
            os.unlink(temp)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)
    p = sub.add_parser("validate")
    p.add_argument("graph")
    p.add_argument("--profile")
    p = sub.add_parser("init")
    p.add_argument("--out", required=True)
    p = sub.add_parser("plan")
    p.add_argument("--graph", required=True)
    p.add_argument("--profile", required=True)
    p.add_argument("--target", required=True)
    p = sub.add_parser("record")
    p.add_argument("--graph", required=True)
    p.add_argument("--profile", required=True)
    p.add_argument("--event", required=True)
    p = sub.add_parser("due")
    p.add_argument("--profile", required=True)
    p.add_argument("--on", required=True)
    args = parser.parse_args()
    try:
        if args.command == "init":
            save(args.out, {"schema_version": 1, "events": []}, create=True)
            result = {"created": args.out}
        elif args.command == "validate":
            graph = load(args.graph)
            validate_graph(graph)
            if args.profile:
                validate_profile(load(args.profile), graph)
            result = {"valid": True}
        elif args.command == "plan":
            result = plan(load(args.graph), load(args.profile), args.target)
        elif args.command == "due":
            result = due_reviews(load(args.profile), args.on)
        else:
            graph, profile, event = load(args.graph), load(args.profile), load(args.event)
            validate_profile(profile, graph)
            updated = {**profile, "events": [*profile["events"], event]}
            validate_profile(updated, graph)
            save(args.profile, updated)
            result = {"recorded": event["id"], "mastery": mastery(updated, event["node"]),
                      "review": review_state(updated, event["node"])}
    except (ValueError, OSError) as error:
        parser.exit(2, f"error: {error}\n")
    print(json.dumps(result, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
