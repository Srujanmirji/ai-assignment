"""Side-by-side comparison of two scan reports. Pure: no I/O, no model."""
from __future__ import annotations

from scanner import Report

TIE_MARGIN = 0.005  # category percentages closer than this count as equal


def _edge(a: float, b: float, margin: float = TIE_MARGIN) -> str:
    return "tie" if abs(a - b) <= margin else ("a" if a > b else "b")


def _share(category: dict) -> float:
    return category["earned"] / category["available"] if category["available"] else 0.0


def _summary(a: Report, b: Report) -> str:
    gap = abs(a.score - b.score)
    both = f"`{a.domain}` scores {a.score}/100 ({a.grade}) and `{b.domain}` scores {b.score}/100 ({b.grade})"
    if gap == 0:
        return f"{both}: the same score."
    leader = a.domain if a.score > b.score else b.domain
    return f"{both}: `{leader}` is {gap} point{'s' if gap != 1 else ''} ahead."


def compare_reports(a: Report, b: Report) -> dict:
    a_cats = {c["id"]: c for c in a.as_dict()["categories"]}
    b_cats = {c["id"]: c for c in b.as_dict()["categories"]}
    categories = [
        {"id": key, "label": a_cats[key]["label"],
         "a": {"earned": a_cats[key]["earned"], "available": a_cats[key]["available"]},
         "b": {"earned": b_cats[key]["earned"], "available": b_cats[key]["available"]},
         "edge": _edge(_share(a_cats[key]), _share(b_cats[key]))}
        for key in a_cats if key in b_cats
    ]
    b_findings = {f.id: f for f in b.findings}
    differences = [
        {"id": f.id, "label": f.label, "category": f.category, "max_points": f.max_points,
         "a": {"status": f.status, "points": f.points}, "b": {"status": g.status, "points": g.points}}
        for f in a.findings if (g := b_findings.get(f.id)) and (f.status, f.points) != (g.status, g.points)
    ]
    differences.sort(key=lambda row: abs(row["a"]["points"] - row["b"]["points"]), reverse=True)
    return {"winner": _edge(a.score, b.score, 0), "summary": _summary(a, b),
            "categories": categories, "differences": differences}


def compare_reply(comparison: dict, a: Report, b: Report, limit: int = 3) -> str:
    """Chat summary of a comparison: the headline, then the checks that differ most."""
    lines = [comparison["summary"]]
    for row in comparison["differences"][:limit]:
        lines.append(f"- {row['label']}: `{a.domain}` {row['a']['points']:g}/{row['max_points']:g}, "
                     f"`{b.domain}` {row['b']['points']:g}/{row['max_points']:g}")
    return "\n".join(lines)
