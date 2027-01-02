"""Local similarity over LLM business profiles.

A profile is turned into a field-weighted bag of tags; similarity is the cosine
of two bags, with the shared tags kept as the human-readable evidence. Each tag
is scaled by its inverse document frequency over the run's profiles (#395, review
RL-1), so a tag shared by most companies (``subscription``) weighs less than one
shared by a few (``euv lithography``), the same idea as the themes' TF-IDF.
"""
from __future__ import annotations

import math

from revenuechaser.module_value_chain import aliases

from . import config


def idf(profiles: dict[str, dict]) -> dict[str, float]:
    """``{tag: idf}`` over ``profiles``: ``log((1 + n) / (1 + df)) + 1``, sklearn's smoothed form, so a tag every
    company carries still weighs 1.0 and a tag one company carries weighs ``log((1 + n) / 2) + 1``."""
    df: dict[str, int] = {}
    for profile in profiles.values():
        for term in set(term_weights(profile)):
            df[term] = df.get(term, 0) + 1
    n = len(profiles)
    return {t: math.log((1 + n) / (1 + d)) + 1.0 for t, d in df.items()}


def term_weights(profile: dict, idf: dict[str, float] | None = None) -> dict[str, float]:
    """Field weight per tag (a tag in two fields sums), times its ``idf`` when one is given."""
    weights: dict[str, float] = {}
    for field, values in (profile or {}).items():
        w = config.FIELD_WEIGHTS.get(field, 0.0)
        if not w:
            continue
        for v in (values or []):
            term = str(v).strip().lower()
            if term:
                weights[term] = weights.get(term, 0.0) + w
    if idf:
        weights = {t: w * idf.get(t, 1.0) for t, w in weights.items()}
    return weights


def cosine(a: dict, b: dict) -> float:
    if not a or not b:
        return 0.0
    shared = set(a) & set(b)
    dot = sum(a[t] * b[t] for t in shared)
    na = math.sqrt(sum(v * v for v in a.values()))
    nb = math.sqrt(sum(v * v for v in b.values()))
    return dot / (na * nb) if na and nb else 0.0


def shared_terms(a: dict, b: dict, top: int = 8) -> list[str]:
    shared = set(a) & set(b)
    return [t for t in sorted(shared, key=lambda t: -(a[t] + b[t]))[:top]]


def score_pair(profile_a: dict, profile_b: dict, idf: dict[str, float] | None = None) -> tuple[float, list[str]]:
    wa, wb = term_weights(profile_a, idf), term_weights(profile_b, idf)
    return cosine(wa, wb), shared_terms(wa, wb)


def all_scores(profiles: dict[str, dict]) -> dict[tuple[str, str], float]:
    """Pairwise cosine for every unordered pair (upper triangle), with the idf of ``profiles``."""
    tickers = sorted(profiles)
    weights = {t: term_weights(profiles[t], idf(profiles)) for t in tickers}
    out: dict[tuple[str, str], float] = {}
    for i, a in enumerate(tickers):
        for b in tickers[i + 1:]:
            out[(a, b)] = cosine(weights[a], weights[b])
    return out


def percentile(score: float, scores: list[float]) -> float:
    """Share of pairs with a lower score (0-100)."""
    if not scores:
        return 0.0
    return round(100.0 * sum(1 for s in scores if s < score) / len(scores), 1)


def peer_lists(profiles: dict[str, dict], top: int = 25, min_score: float = config.PEER_MIN_SCORE,
               min_shared: int = config.PEER_MIN_SHARED):
    """Vectorised top-``top`` peers per ticker → ``(peers, nonzero_scores)``.

    A sparse cosine matrix keeps a few thousand tickers to seconds instead of the
    O(n^2) Python loop. ``nonzero_scores`` is the **upper triangle** (i < j) of
    the pairwise scores with the zero pairs left out; the percentile is ranked
    over it. The weights carry the idf of ``profiles``. A peer under ``min_score``
    or with fewer than ``min_shared`` shared tags is left out of the list (#395,
    review RL-3: the tail of a top-25 was names sharing one weak tag); each kept
    peer carries ``n_shared``, the number of tags the two profiles share.
    """
    import numpy as np
    from scipy.sparse import csr_matrix, triu

    tickers = sorted(profiles)
    scale = idf(profiles)
    weights = {t: term_weights(profiles[t], scale) for t in tickers}
    vocab: dict[str, int] = {}
    rows, cols, data = [], [], []
    for i, t in enumerate(tickers):
        for term, w in weights[t].items():
            j = vocab.get(term)
            if j is None:
                j = vocab[term] = len(vocab)
            rows.append(i)
            cols.append(j)
            data.append(w)
    if not rows:
        return {t: [] for t in tickers}, []

    M = csr_matrix((data, (rows, cols)), shape=(len(tickers), len(vocab)),
                   dtype="float64")
    inv = 1.0 / np.maximum(np.sqrt(M.multiply(M).sum(axis=1)).A1, 1e-12)
    M = M.multiply(inv[:, None]).tocsr()
    S = (M @ M.T).tocsr()
    # Only the upper triangle, no self-pairs, no zero-score pairs: the tag fallback ranks a peer among the
    # pairs that share a tag (#395, #2264 BD-P8-F3).
    scores = [float(x) for x in triu(S, k=1).tocsr().data if x > 0]

    out: dict[str, list] = {}
    for i, t in enumerate(tickers):
        row = S.getrow(i)
        idx, vals = row.indices, row.data
        keep = idx != i
        idx, vals = idx[keep], vals[keep]
        # Walk the whole sorted row until ``top`` peers pass the filters: cutting to ``top`` first left fewer (#2257 F8).
        order = np.argsort(-vals, kind="stable")
        out[t] = []
        for k in order:
            if len(out[t]) >= top or vals[k] < min_score:     # sorted: every later score is lower too
                break
            peer = tickers[int(idx[k])]
            n_shared = len(set(weights[t]) & set(weights[peer]))
            if n_shared < min_shared:
                continue
            out[t].append({"peer": peer, "score": round(float(vals[k]), 4), "score_raw": float(vals[k]),
                           "shared": shared_terms(weights[t], weights[peer]), "n_shared": n_shared})
    return out, scores


# --- Similarity v2 (#669, plan 2026-10-30 Step 2): embeddings + customer/supplier + structure -----------------

STRUCT_FIELDS = ("business_model", "channel", "stage", "sector")


def party_key(name, names: dict | None = None, filer: str = "") -> str | None:
    """Who a profile's customer or supplier is, by Value Chain's own rule (#2396): the issuer's ticker when
    ``aliases.resolve`` finds one (``names``: ``aliases.spine_names``), so two spellings of one company are one party;
    else ``name:`` and its strict key. None for a name that is no company ("Customer A", "retailers"). ``filer`` is the
    company whose profile it is."""
    name = str(name or "").strip()
    if not name or aliases.unnamed(name):
        return None
    hit = aliases.resolve(name, names, filer)
    if hit is None and not aliases.spine_candidate(name):
        return None
    return aliases.counterparty({"dst_ticker": hit["ticker"] if hit else "", "dst_name": name})


def chain_sets(pj: dict | None, names: dict | None = None, filer: str = "") -> tuple[set[str], set[str]]:
    """``(types, parties)`` of a v3 profile's customers (``c:``) and suppliers (``s:``); a party is its ``party_key``.

    A party the filing does not name ("Customer A", "undisclosed customer") keeps its type and gives no name: two
    companies that both withhold a name share no counterparty (#2273 item 17)."""
    types, parties = set(), set()
    for side, key in (("c", "customers"), ("s", "suppliers")):
        for p in (pj or {}).get(key) or []:
            if not isinstance(p, dict):
                continue
            t = str(p.get("type") or "").strip().lower()
            if t:
                types.add(f"{side}:{t}")
            key = party_key(p.get("name"), names, filer)
            if key:
                parties.add(key)
    return types, parties


def _binary(sets: list[set[str]]):
    from scipy.sparse import csr_matrix
    vocab: dict[str, int] = {}
    rows, cols = [], []
    for i, s in enumerate(sets):
        for v in s:
            rows.append(i)
            cols.append(vocab.setdefault(v, len(vocab)))
    return csr_matrix(([1.0] * len(rows), (rows, cols)), shape=(len(sets), max(1, len(vocab))), dtype="float32")


def vector_mean(vectors: dict):
    """The mean of the company vectors, a company without one left out; ``None`` when nobody has one. A broken vector
    (a NaN in it) is left out too: in the mean it would empty the whole board."""
    import numpy as np

    rows = [np.asarray(vectors[t], dtype="float32") for t in sorted(vectors)]
    rows = [v for v in rows if v.any() and np.isfinite(v).all()]
    return np.mean(rows, axis=0) if rows else None


class Blend:
    """The blended score matrix of one run, available row by row (#1132).

    Built once from the run's profiles, it holds the company vectors, the chain sets, the structure codes and the
    tag weights; ``block`` scores a band of rows against every ticker and ``top`` cuts one row to its peers. Both
    ``blended_peer_lists`` (every row) and the incremental Refresh (only the rows a changed profile touches) read
    the same matrix through it, so the two paths cannot drift apart.

    The shared-party bonus goes to two companies that name the same third one. A direct edge (A names B) earns
    nothing (#2396): a customer is no peer, and Value Chain shows that link. ``names`` is ``aliases.spine_names``.

    The company vectors are centred (#2669): ``mean`` is taken out of each one and the rest brought back to length 1,
    so ``s_do`` compares what sets two companies apart and not the wording every annual report shares. It runs from
    -1 to 1. A company without a vector stays at zero. ``mean`` is ``vector_mean`` of these vectors when it is not
    given; an incremental Refresh gives the one its carried scores were made with.
    """

    def __init__(self, profiles: dict[str, dict], pjs: dict[str, dict], vectors: dict,
                 sectors: dict | None = None, names: dict | None = None, mean=None):
        import numpy as np

        self.tickers = sorted(profiles)
        self.index = {t: i for i, t in enumerate(self.tickers)}
        n = len(self.tickers)
        dim = len(next(iter(vectors.values()))) if vectors else 1
        self._E = np.zeros((n, dim), dtype="float32")
        for i, t in enumerate(self.tickers):
            if t in vectors:
                self._E[i] = vectors[t]
        has = self._E.any(axis=1)
        if has.any():
            self._E[has] -= vector_mean(vectors) if mean is None else np.asarray(mean, dtype="float32")
            norm = np.linalg.norm(self._E, axis=1, keepdims=True)
            # A vector equal to the mean (a board of one company) leaves rounding dust: no direction to compare.
            self._E = np.divide(self._E, norm, out=np.zeros_like(self._E), where=norm > 1e-6)
        chains = [chain_sets(pjs.get(t), names, t) for t in self.tickers]
        self._T = _binary([c[0] for c in chains])
        # A profile that lists its own company or unit would turn every company naming it into a shared party.
        self._N = _binary([c[1] - {aliases.issuer(t)} for t, c in zip(self.tickers, chains)])
        self._t_size = np.asarray(self._T.sum(axis=1)).ravel()
        self._codes = []
        for f in STRUCT_FIELDS:
            # Both branches parenthesised: a missing sector reads "" (no code), never "none" shared by all (#2257 F2).
            vals = [str(((sectors or {}).get(t) or "") if f == "sector" else ((pjs.get(t) or {}).get(f) or ""))
                    .strip().lower() for t in self.tickers]
            index = {v: k for k, v in enumerate(sorted({v for v in vals if v}))}
            self._codes.append(np.asarray([index.get(v, -1) for v in vals]))
        scale = idf(profiles)
        self.weights = {t: term_weights(profiles[t], scale) for t in self.tickers}

    def __len__(self) -> int:
        return len(self.tickers)

    def block(self, rows):
        """The scores of ``rows`` (ticker indices) against every ticker, as one ``len(rows) x n`` float32 array."""
        import numpy as np

        r = np.asarray(list(rows), dtype="int64")
        s_do = self._E[r] @ self._E.T
        inter = (self._T[r] @ self._T.T).toarray()
        union = self._t_size[r, None] + self._t_size[None, :] - inter
        jac = np.divide(inter, union, out=np.zeros_like(inter), where=union > 0)
        named = ((self._N[r] @ self._N.T).toarray() > 0).astype("float32")
        s_struct = sum(((c[r, None] == c[None, :]) & (c[r, None] >= 0)).astype("float32") for c in self._codes)
        return (config.W_DO * s_do + config.W_CHAIN * (config.W_CHAIN_TYPES * jac + config.W_CHAIN_NAMES * named)
                + config.W_STRUCT * s_struct / len(STRUCT_FIELDS)).astype("float32")

    def row(self, ticker: str):
        """One ticker's scores against every ticker (its own entry included)."""
        return self.block([self.index[ticker]])[0]

    def entry(self, focal: str, peer: str, score: float) -> dict:
        """One peer entry: the score and the tags the two profiles share as its evidence."""
        wa, wb = self.weights[focal], self.weights[peer]
        return {"peer": peer, "score": round(float(score), 4), "score_raw": float(score),
                "shared": shared_terms(wa, wb), "n_shared": len(set(wa) & set(wb))}

    def top(self, focal: str, row, top: int) -> list[dict]:
        """The top-``top`` peers of ``focal`` from its score ``row`` (itself and every score of zero or below left out)."""
        import numpy as np

        i = self.index[focal]
        n = len(self.tickers)
        if n < 2:
            return []
        row = np.asarray(row).copy()
        row[i] = -np.inf
        k = min(top, n - 1)
        sel = np.argpartition(-row, k - 1)[:k]
        sel = sel[np.argsort(-row[sel])]
        out = []
        for j in sel:
            if row[j] <= 0:
                continue
            out.append(self.entry(focal, self.tickers[int(j)], row[j]))
        return out


def blended_peer_lists(profiles: dict[str, dict], pjs: dict[str, dict], vectors: dict, sectors: dict | None = None,
                       top: int = 25, chunk: int = 256, names: dict | None = None, mean=None):
    """Top-``top`` peers per ticker on ``W_DO s_do + W_CHAIN s_chain + W_STRUCT s_struct`` -> ``(peers, scores)``.

    ``s_do`` is the cosine of the centred company vectors (``embeddings.company_vectors``, ``Blend``; a ticker without
    one scores 0 on it). ``s_chain`` = ``W_CHAIN_TYPES`` x Jaccard of the customer/supplier types + ``W_CHAIN_NAMES`` when the two
    name a customer or supplier in common. ``s_struct`` is the share of ``STRUCT_FIELDS``
    both fill with the same value. ``scores`` is the upper triangle (i < j) as one float32 array, for the percentile. The pairs
    are scored in row chunks, so memory stays ``chunk x n``, never ``n x n``. Each peer keeps the shared tags as evidence.
    ``names`` (``aliases.spine_names``) resolves the parties to tickers; without it only the hand-kept aliases do.
    ``mean`` is ``Blend``'s.
    """
    import numpy as np

    tickers = sorted(profiles)
    n = len(tickers)
    if n < 2:
        return {t: [] for t in tickers}, np.zeros(0, dtype="float32")
    blend = Blend(profiles, pjs, vectors, sectors, names, mean)
    peers: dict[str, list] = {}
    upper = []
    for a in range(0, n, chunk):
        b = min(n, a + chunk)
        s = blend.block(range(a, b))
        for r in range(b - a):
            i = a + r
            upper.append(s[r, i + 1:])
            peers[tickers[i]] = blend.top(tickers[i], s[r], top)
    return peers, np.concatenate(upper)
