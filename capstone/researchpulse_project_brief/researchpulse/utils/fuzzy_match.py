"""
Dependency-free fuzzy title matcher.

Design borrowed from PaperOrchestra's literature-review-agent skill
(github.com/Ar9av/PaperOrchestra) — a pure Python, no-API-key, no-LLM
Levenshtein similarity check used as Layer 2 of the citation verifier.
This is our own implementation of the same idea, not copied code.
"""
from __future__ import annotations


def levenshtein_distance(a: str, b: str) -> int:
    """Classic DP edit distance. O(len(a) * len(b)), fine for titles."""
    a, b = a.lower().strip(), b.lower().strip()
    if a == b:
        return 0
    if len(a) == 0:
        return len(b)
    if len(b) == 0:
        return len(a)

    prev_row = list(range(len(b) + 1))
    for i, ca in enumerate(a, start=1):
        curr_row = [i] + [0] * len(b)
        for j, cb in enumerate(b, start=1):
            cost = 0 if ca == cb else 1
            curr_row[j] = min(
                curr_row[j - 1] + 1,      # insertion
                prev_row[j] + 1,          # deletion
                prev_row[j - 1] + cost,   # substitution
            )
        prev_row = curr_row
    return prev_row[-1]


def title_similarity(title_a: str, title_b: str) -> float:
    """
    Returns a 0-100 similarity score (higher = more similar), the same
    scale used by PaperOrchestra's matcher. Score = (1 - normalized edit
    distance) * 100.
    """
    if not title_a or not title_b:
        return 0.0
    dist = levenshtein_distance(title_a, title_b)
    max_len = max(len(title_a), len(title_b))
    if max_len == 0:
        return 100.0
    similarity = (1 - dist / max_len) * 100
    return round(max(0.0, similarity), 2)


def best_title_match(query_title: str, candidates: list[dict], title_key: str = "title") -> tuple[dict | None, float]:
    """
    Given a query title and a list of candidate paper dicts, return the
    best-matching candidate and its similarity score.
    """
    best_candidate = None
    best_score = 0.0
    for cand in candidates:
        cand_title = cand.get(title_key) or ""
        score = title_similarity(query_title, cand_title)
        if score > best_score:
            best_score = score
            best_candidate = cand
    return best_candidate, best_score


# L2 threshold: PaperOrchestra's literature-review-agent accepts matches
# with Levenshtein similarity > 70. We reuse the same threshold.
L2_MATCH_THRESHOLD = 70.0


if __name__ == "__main__":
    # Quick smoke test
    t1 = "Agricultural Subsidies and Poverty Reduction in the Mekong Delta"
    t2 = "Agricultural subsidies and poverty reduction in the Mekong Delta"
    t3 = "A completely unrelated paper about quantum computing"
    print("Identical (case-insensitive):", title_similarity(t1, t2))
    print("Unrelated:", title_similarity(t1, t3))
    assert title_similarity(t1, t2) > L2_MATCH_THRESHOLD
    assert title_similarity(t1, t3) < L2_MATCH_THRESHOLD
    print("OK — fuzzy_match.py self-test passed")
