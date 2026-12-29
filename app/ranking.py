"""Puts the most likely real alarms on top, and learns from the answers people give.

Until there are enough answers, a simple rule sorts the list. After that a small model takes
over, but only if it does better than the rule on the newest answers. Nothing is ever hidden.
"""
from __future__ import annotations

import math

import numpy as np
import sqlalchemy as sa

from . import db, phases
from . import engine as E

LEAST, LEAST_EACH = 200, 30
_kept = {"n": -1, "score": None, "about": None}


def facts(parts, cfg):
    """Numbers that describe one message."""
    worst = 0.0
    for p in parts:
        if p["side"] == "silent":
            continue
        pair = [None, 100.0] if p["sensor"] == E.SHARE else cfg["sensors"].get(p["sensor"], {}).get("limits", {}).get(p["state"], [None, None])
        band = pair[1] - pair[0] if None not in pair else abs(p["limit"])
        worst = max(worst, abs(p["peak"] - p["limit"]) / (band or 1))
    kinds = {(p["sensor"], p["state"], p["side"]) for p in parts}
    active = sum(p["active_s"] for p in parts)
    return {"over": min(worst, 10.0), "hours": active / 3600, "times": sum(p["times"] for p in parts), "causes": len(kinds)}


def _x(a, seen):
    f = a["facts"] or {}
    r, n = [sum(x) for x in zip(*[seen.get((a["machine_id"], *c), (0, 0)) for c in a["causes"]])] or [0, 0]
    return [math.log1p(10 * f.get("over", 0)), math.log1p(f.get("hours", 0)), math.log1p(f.get("times", 1)), math.log1p(f.get("causes", 1)),
            (r + 1) / (n + 2), math.log1p(n)]


def _rule(x):
    """Far over the limit, for long, and often real before."""
    return x[4] * (0.5 + min(x[0], 2.4) / 2.4 + min(x[1], 2.4) / 2.4)


def _fit(X, y):
    """Logistic regression with a small penalty."""
    mu, sd = X.mean(0), X.std(0) + 1e-9
    A = np.c_[np.ones(len(X)), (X - mu) / sd]
    w, pen = np.zeros(A.shape[1]), np.r_[1e-6, np.ones(X.shape[1])]
    for _ in range(30):
        p = 1 / (1 + np.exp(-np.clip(A @ w, -30, 30)))
        step = np.linalg.solve((A.T * (p * (1 - p) + 1e-9)) @ A + np.diag(pen), A.T @ (y - p) - pen * w)
        w += step
        if np.abs(step).max() < 1e-8:
            break
    return lambda Z: 1 / (1 + np.exp(-np.clip(np.c_[np.ones(len(Z)), (np.atleast_2d(Z) - mu) / sd] @ w, -30, 30)))


def auc(score, y):
    """How often a real alarm is placed above a false one. 0.5 is a coin toss."""
    a, b = np.asarray(score)[y == 1], np.asarray(score)[y == 0]
    return float(((a[:, None] > b).mean() + 0.5 * (a[:, None] == b).mean())) if len(a) and len(b) else 0.5


def train(answered):
    """Learn from answered alarms, oldest first. Gives back (score function, facts for the page)."""
    seen, X, y = {}, [], []
    for a in answered:
        X.append(_x(a, seen))           # only what was known before this answer
        real = a["answer"] == "real"
        y.append(int(real))
        for cause in a["causes"]:
            r, n = seen.get(k := (a["machine_id"], *cause), (0, 0))
            seen[k] = (r + real, n + 1)
    X, y = np.array(X, float).reshape(-1, 6), np.array(y)
    about = {"answers": len(y), "real": int(y.sum()), "need": LEAST, "model": False, "rule_auc": None, "model_auc": None}
    model = None
    if len(y) >= LEAST and min(y.sum(), len(y) - y.sum()) >= LEAST_EACH:
        cut = int(len(y) * 0.7)
        about["rule_auc"] = auc([_rule(x) for x in X[cut:]], y[cut:])
        about["model_auc"] = auc(_fit(X[:cut], y[:cut])(X[cut:]), y[cut:])
        if about["model_auc"] > about["rule_auc"]:
            model = _fit(X, y)
            about["model"] = True

    def score(a):
        x = _x(a, seen)
        return float(model(np.array([x]))[0]) if model else _rule(x)
    return score, about


def current():
    t = db.alarms.c
    newest = db.one(sa.select(sa.func.count(), sa.func.max(t.answered_at)).where(t.answer.is_not(None)))
    key = tuple(newest.values())
    if _kept["n"] != key:
        rows = db.rows(sa.select(t.machine_id, t.causes, t.facts, t.answer).where(t.answer.in_(("real", "false"))).order_by(t.answered_at, t.id))
        score, about = train(rows)
        _kept.update(n=key, score=score, about=about)
    return _kept["score"], _kept["about"]


def sort(alarms):
    """Open alarms with the most likely real ones first."""
    if not phases.on(4):
        return sorted(alarms, key=lambda a: -a["start"]), None
    score, about = current()
    for a in alarms:
        a["score"] = score(a)
        # an alarm that says nobody is watching always comes first
        a["silent"] = any(c[2] == "silent" for c in a["causes"])
    return sorted(alarms, key=lambda a: (not a["silent"], -a["score"], -a["start"])), about
