"""Measures how fairly the AI grades students' reasons and open answers, against labelled answers.

    PYTHONPATH=. python scripts/eval_feedback.py path/to/labelled-examples.json --runs 3

It runs the real path (reasoning.feedback for choice reasons, feedback.open_feedback for open answers)
with the configured AI provider, several times per answer, and reports:
  too strict   answers a fair teacher accepts (S) that were not marked solid
  too lenient  answers that aren't good enough (P, O, N) that were marked solid
  wrong pick   wrong picks that got no feedback, or a verdict other than off
  asks more    solid comments that still end in a question or a "think about"
  consistent   answers that got the same verdict in every run (all, and leaving out borderline E)
Borderline answers (E) count only towards consistency. Labels are explained in each cases file.
"""

import argparse
import collections
import json
import re
import sys
import time
from concurrent.futures import ThreadPoolExecutor

from backend import ai, feedback, lessons, reasoning

NOT_SOLID = {"P", "O", "N"}


def _questions(data: dict) -> dict:
    if "questions" in data:
        return data["questions"]
    if data.get("lesson") == lessons.BUILTIN["id"]:
        return lessons.normalize(lessons.BUILTIN)["tasks"]
    sys.exit(f"Unknown lesson {data.get('lesson')!r}.")


def grade(q: dict, case: dict) -> dict | None:
    if case["type"] == "choice":
        exercise = {k: q.get(k) for k in ("prompt", "code", "options", "answer", "explanation", "misconceptions", "key_ideas")}
        return reasoning.feedback(exercise, case["pick"], case["text"])
    return feedback.open_feedback(q, case["text"])


# Kept apart from reasoning.settled, so the same check also measures code from before it existed.
ASKS = re.compile(r"\?|\b(think about|consider|try (to|naming|adding|explaining)|you (could|might) add|next time|to go further)\b", re.I)


def _asks_more(text: str) -> bool:
    return bool(ASKS.search(text))


def evaluate(path: str, runs: int, workers: int) -> dict:
    data = json.load(open(path, encoding="utf-8"))
    questions = _questions(data)
    cases = data["cases"]
    jobs = [(i, r) for i in range(len(cases)) for r in range(runs)]

    def one(job):
        i, _ = job
        c = cases[i]
        start = time.monotonic()
        out = grade(questions[c["type"]][c["variant"]], c)
        return i, out, time.monotonic() - start

    results = collections.defaultdict(list)
    seconds = []
    with ThreadPoolExecutor(workers) as pool:
        for i, out, took in pool.map(one, jobs):
            results[i].append(out)
            seconds.append(took)

    tally = collections.Counter()
    rows = []
    for i, c in enumerate(cases):
        outs = results[i]
        verdicts = [(o or {}).get("verdict") for o in outs]
        wrong_pick = c["type"] == "choice" and c["pick"] != questions["choice"][c["variant"]]["answer"]
        for o, v in zip(outs, verdicts):
            tally["gradings"] += 1
            if (o or {}).get("source") != "ai":
                tally["not from the AI"] += 1
            if c["label"] == "S":
                tally["S gradings"] += 1
                tally["too strict"] += v != "solid"
            if c["label"] in NOT_SOLID:
                tally["not-solid gradings"] += 1
                tally["too lenient"] += v == "solid"
            if wrong_pick:
                tally["wrong-pick gradings"] += 1
                tally["wrong pick mishandled"] += v != "off"
            if v == "solid":
                tally["solid gradings"] += 1
                tally["asks more"] += _asks_more(o["feedback"])
        tally["cases"] += 1
        tally["consistent"] += len(set(verdicts)) == 1
        if c["label"] != "E":
            tally["clear cases"] += 1
            tally["clear consistent"] += len(set(verdicts)) == 1
        rows.append({**{k: c[k] for k in ("id", "type", "label", "text")}, "verdicts": verdicts, "feedback": [(o or {}).get("feedback") for o in outs]})
    seconds.sort()
    timing = {"median": seconds[len(seconds) // 2], "p95": seconds[int(len(seconds) * 0.95)]} if seconds else {}
    return {"file": path, "tally": dict(tally), "seconds": timing, "rows": rows}


def _pct(n: int, d: int) -> str:
    return f"{n}/{d} ({100 * n / d:.0f}%)" if d else "-"


def report(result: dict) -> None:
    t = collections.Counter(result["tally"])
    print(f"\n{result['file']}")
    print(f"  too strict    {_pct(t['too strict'], t['S gradings'])}")
    print(f"  too lenient   {_pct(t['too lenient'], t['not-solid gradings'])}")
    print(f"  wrong pick    {_pct(t['wrong pick mishandled'], t['wrong-pick gradings'])} mishandled")
    print(f"  asks more     {_pct(t['asks more'], t['solid gradings'])} of solid comments")
    print(f"  consistent    {_pct(t['consistent'], t['cases'])} of answers, {_pct(t['clear consistent'], t['clear cases'])} leaving out borderline ones")
    print(f"  not from AI   {_pct(t['not from the AI'], t['gradings'])} (fallbacks, errors)")
    if result["seconds"]:
        print(f"  seconds       median {result['seconds']['median']:.1f}, 95th percentile {result['seconds']['p95']:.1f}")
    for r in result["rows"]:
        bad = (r["label"] == "S" and any(v != "solid" for v in r["verdicts"])) or (r["label"] in NOT_SOLID and "solid" in r["verdicts"])
        if bad:
            print(f"    [{r['label']}] {','.join(str(v) for v in r['verdicts']):<20} {r['text'][:110]}")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("files", nargs="+")
    parser.add_argument("--runs", type=int, default=3)
    parser.add_argument("--workers", type=int, default=6)
    parser.add_argument("--out", help="write every grading to this JSON file")
    args = parser.parse_args()
    if not ai.available():
        sys.exit(ai.NOT_SET_UP)
    results = [evaluate(f, args.runs, args.workers) for f in args.files]
    for r in results:
        report(r)
    if args.out:
        json.dump(results, open(args.out, "w", encoding="utf-8"), ensure_ascii=False, indent=1)


if __name__ == "__main__":
    main()
