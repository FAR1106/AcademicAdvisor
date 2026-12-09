"""Make a test copy of the UIUC dataset with deliberately changed prerequisites.

The originals in data/raw/ are not touched. Output goes to data/raw/test-shuffled/:

    uiuc-catalog-2019-fa-shuffled.csv   catalog with the "Prerequisite: ..." sentences rewritten
    uiuc-prerequisites-shuffled.csv     the one-code-per-column prerequisite file, matching
    CHANGES.csv                         every course whose prerequisites changed (old -> new)

Use it to check that answers come from the uploaded dataset and not from what the
model remembers about the real UIUC catalog.

    python scripts/shuffle_prerequisites.py            # same result every run (seed 2026)
    python scripts/shuffle_prerequisites.py --seed 7   # a different mix
"""
from __future__ import annotations

import argparse
import csv
import random
import re
from pathlib import Path

BASE = Path(__file__).resolve().parents[1]
RAW = BASE / "data" / "raw"
OUT = RAW / "test-shuffled"
SUBJECTS = ("CS", "MATH", "STAT", "ECE")

# Memorable changes to test with first. "" means: no prerequisites at all.
FIXED = {
    "CS 225": ["MATH 241", "STAT 200"],
    "CS 374": [],
    "CS 241": ["CS 374"],
    "CS 173": ["MATH 231"],
    "CS 233": ["ECE 110"],
    "CS 411": ["STAT 400"],
    "CS 440": ["MATH 415"],
    "MATH 241": ["MATH 220"],
    "MATH 415": [],
    "STAT 400": ["CS 225"],
    "ECE 220": ["MATH 241"],
    "CS 125": ["MATH 221"],
}

# Same pattern the app uses to read prerequisites out of a description.
PREREQ_SENTENCE = re.compile(r"\s*\b(?:pre-?requisites?|prereqs?)\s*[:\-]\s*[^.]*(?:\.(?!\s|$)[^.]*)*\.?", re.I)


def number(code: str) -> int:
    m = re.search(r"(\d+)", code)
    return int(m.group(1)) if m else 0


def sentence(prereqs: list[str]) -> str:
    return "Prerequisite: " + " and ".join(prereqs) + "." if prereqs else ""


def rewrite(text: str, prereqs: list[str]) -> str:
    """Replace the prerequisite sentence (or add one) so it states exactly `prereqs`."""
    new = sentence(prereqs)
    if PREREQ_SENTENCE.search(text or ""):
        marker = "\x00PREREQ\x00"
        text = PREREQ_SENTENCE.sub(" " + marker, text, count=1)
        text = PREREQ_SENTENCE.sub("", text)  # drop any second prerequisite sentence
        text = text.replace(marker, new)
    elif new:
        text = (text.rstrip() + " " + new) if text and text.strip() else new
    return re.sub(r"\s{2,}", " ", text).strip()


def on_cycle(graph: dict[str, list[str]], course: str) -> bool:
    """True if following prerequisites from `course` leads back to it."""
    seen, stack = set(), list(graph.get(course, []))
    while stack:
        node = stack.pop()
        if node == course:
            return True
        if node not in seen:
            seen.add(node)
            stack.extend(graph.get(node, []))
    return False


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--seed", type=int, default=2026)
    args = ap.parse_args()
    rng = random.Random(args.seed)

    with open(RAW / "uiuc-prerequisites.csv", encoding="utf-8", newline="") as f:
        rows = list(csv.reader(f))
    header, prereq_rows = rows[0], rows[1:]
    original = {r[0]: [c for c in r[2:] if c.strip()] for r in prereq_rows}

    with open(RAW / "uiuc-catalog-2019-fa.csv", encoding="utf-8", newline="") as f:
        reader = csv.DictReader(f)
        fields = reader.fieldnames
        catalog = list(reader)

    targets = sorted(c for c in original if c.split(" ")[0] in SUBJECTS)
    pool = [c for c in targets if number(c) >= 100]  # skip odd codes like "MATH 2"
    missing = [code for course, reqs in FIXED.items() for code in [course, *reqs] if code not in original]
    if missing:
        raise SystemExit(f"Courses in FIXED are not in the dataset: {missing}")

    new = dict(original)
    for course in targets:
        if course in FIXED:
            new[course] = FIXED[course]
            continue
        lower = [c for c in pool if number(c) < number(course) and c != course]
        roll = rng.random()
        if original[course]:
            if roll < 0.15:
                new[course] = []                                         # remove all
            elif roll < 0.75 and lower:
                new[course] = sorted(rng.sample(lower, min(len(lower), rng.choice((1, 1, 2, 2, 3)))))  # replace
        elif roll < 0.25 and lower:
            new[course] = sorted(rng.sample(lower, min(len(lower), rng.choice((1, 2)))))  # add where there were none

    # A change must not create a loop (A needs B needs A). The original data already has a few
    # (paired courses like CHEM 202/203); those are left alone. Undo random changes that loop.
    for course in FIXED:
        if on_cycle(new, course):
            raise SystemExit(f"The fixed change for {course} creates a prerequisite loop; edit FIXED")
    for course in targets:
        if course not in FIXED and new[course] != original[course] and on_cycle(new, course):
            new[course] = original[course]

    changed = [c for c in targets if new[c] != original[c]]

    OUT.mkdir(parents=True, exist_ok=True)
    width = len(header) - 2
    with open(OUT / "uiuc-prerequisites-shuffled.csv", "w", encoding="utf-8", newline="") as f:
        w = csv.writer(f, lineterminator="\n")
        w.writerow(header)
        for r in prereq_rows:
            if r[0] in changed:
                items = new[r[0]]
                r = [r[0], str(len(items)), *items]
            w.writerow(r)

    for row in catalog:
        code = f"{row['Subject']} {row['Number']}"
        if code in changed:
            row["Description"] = rewrite(row["Description"], new[code])
            if row.get("Section Info") and PREREQ_SENTENCE.search(row["Section Info"]):
                row["Section Info"] = rewrite(row["Section Info"], new[code])
    with open(OUT / "uiuc-catalog-2019-fa-shuffled.csv", "w", encoding="utf-8", newline="") as f:
        w = csv.DictWriter(f, fieldnames=fields, lineterminator="\n")
        w.writeheader()
        w.writerows(catalog)

    with open(OUT / "CHANGES.csv", "w", encoding="utf-8", newline="") as f:
        w = csv.writer(f, lineterminator="\n")
        w.writerow(["Course", "Change", "Original prerequisites", "New prerequisites"])
        for c in sorted(changed, key=lambda c: (c not in FIXED, c)):
            kind = "removed all" if not new[c] else "added" if not original[c] else "replaced"
            w.writerow([c, kind, ", ".join(original[c]) or "(none)", " and ".join(new[c]) or "(none)"])

    print(f"{len(changed)} of {len(targets)} {'/'.join(SUBJECTS)} courses changed; wrote {OUT}")


if __name__ == "__main__":
    main()
