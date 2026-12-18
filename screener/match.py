"""Two-stage fuzzy matcher.

Stage 1 (recall): score every query against every list name with three cheap
measures and keep the best few dozen candidates per query.
Stage 2 (precision): rescore those candidates with a composite score and keep
the best-scoring name per listed entity.
"""
from dataclasses import dataclass

import numpy as np
from rapidfuzz import fuzz, process

from .load import ListName
from .normalize import normalize

STAGE1_FLOOR = 60        # anything below this can never reach a usable threshold
STAGE1_KEEP = 40         # candidates kept per query per measure
MISSING_TOKEN_PENALTY = 0.07


@dataclass
class Hit:
    score: float
    method: str          # which measure produced the score
    name: ListName


def token_alignment(q: str, c: str) -> float:
    """Score names where one side has extra words (a missing middle name).

    Pair each word of the shorter name with its best unused word in the longer
    name, average those similarities weighted by word length, then deduct 7%
    for every word left unpaired. Needs two words on the shorter side: one
    shared word ("ALI") is not evidence of a match.
    """
    short, long_ = sorted((q.split(), c.split()), key=len)
    if len(short) < 2:
        return 0.0
    free, total, weight = list(long_), 0.0, 0
    for tok in sorted(short, key=len, reverse=True):
        best = max(free, key=lambda t: fuzz.ratio(tok, t))
        total += fuzz.ratio(tok, best) * len(tok)
        weight += len(tok)
        free.remove(best)
    return (total / weight) * max(0.75, 1 - MISSING_TOKEN_PENALTY * len(free))


def composite(q: str, c: str) -> tuple[float, str]:
    """Best of three views of the same pair of normalised names."""
    scores = {
        "token_sort": fuzz.token_sort_ratio(q, c),                       # word order
        "compact": fuzz.ratio(q.replace(" ", ""), c.replace(" ", "")),   # spacing
        "token_align": token_alignment(q, c),                            # missing words
    }
    method = max(scores, key=scores.get)
    return round(scores[method], 1), method


class Screener:
    def __init__(self, names: list[ListName]):
        self.names = names
        self.is_ind = np.array([n.etype == "individual" for n in names])
        self.norm = [normalize(n.name, n.etype != "individual") for n in names]
        self.compact = [s.replace(" ", "") for s in self.norm]

    def _stage1(self, q_ind: list[str], q_ent: list[str]) -> np.ndarray:
        """Return a queries x names matrix of the best cheap score."""
        best = np.zeros((len(q_ind), len(self.names)), dtype=np.uint8)
        # Individuals are compared without legal-suffix stripping, companies with it.
        for queries, mask in ((q_ind, self.is_ind), (q_ent, ~self.is_ind)):
            idx = np.flatnonzero(mask)
            cands = [self.norm[i] for i in idx]
            ccomp = [self.compact[i] for i in idx]
            kw = dict(score_cutoff=STAGE1_FLOOR, dtype=np.uint8, workers=-1)
            m = process.cdist(queries, cands, scorer=fuzz.token_sort_ratio, **kw)
            m = np.maximum(m, process.cdist([q.replace(" ", "") for q in queries], ccomp,
                                            scorer=fuzz.ratio, **kw))
            # token_set finds names that contain all the query's words
            m = np.maximum(m, process.cdist(queries, cands, scorer=fuzz.token_set_ratio,
                                            score_cutoff=85, dtype=np.uint8, workers=-1))
            best[:, idx] = m
        return best

    def screen(self, queries: list[str], floor: float = 70.0, chunk: int = 500) -> list[list[Hit]]:
        """Screen names. Returns, per query, entity-level hits scoring >= floor,
        best first. Apply the alerting threshold on top of this."""
        results = []
        for start in range(0, len(queries), chunk):
            part = queries[start:start + chunk]
            q_ind = [normalize(q, False) for q in part]
            q_ent = [normalize(q, True) for q in part]
            stage1 = self._stage1(q_ind, q_ent)
            for row, (qi, qe) in enumerate(zip(q_ind, q_ent)):
                scores = stage1[row]
                keep = min(STAGE1_KEEP, len(scores))
                top = np.argpartition(scores, -keep)[-keep:]
                by_entity: dict[str, Hit] = {}
                for i in top:
                    if scores[i] < STAGE1_FLOOR:
                        continue
                    q = qi if self.is_ind[i] else qe
                    score, method = composite(q, self.norm[i])
                    name = self.names[i]
                    if score >= floor and (name.uid not in by_entity or score > by_entity[name.uid].score):
                        by_entity[name.uid] = Hit(score, method, name)
                results.append(sorted(by_entity.values(), key=lambda h: -h.score))
        return results
