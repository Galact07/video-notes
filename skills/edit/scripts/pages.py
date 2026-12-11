"""Caption line-breaking the way a human editor does it.

Scores every possible way to split the words into caption pages (dynamic programming)
and picks the most natural one:
  - never break mid-phrase on weak words ("the", "to", "you", "that" ...)
  - prefer breaks at punctuation and at real pauses
  - never run a sentence end and a new sentence on the same page
  - keep pages near the target word count, within the character limit
"""
import re

WEAK_END = {
    "a", "an", "the", "to", "of", "and", "or", "but", "so", "that", "this", "these", "those", "i", "you", "we",
    "they", "he", "she", "it", "my", "your", "our", "their", "his", "her", "its", "in", "on", "at", "for", "with",
    "from", "by", "is", "am", "are", "was", "were", "be", "been", "will", "can", "could", "would", "should",
    "just", "very", "really", "if", "then", "than", "as", "into", "about", "like", "me", "us", "how", "what",
    "when", "where", "why", "who", "which", "do", "does", "did", "have", "has", "had", "not", "no", "all",
    "every", "some", "any", "more", "most",
}


def _norm(w):
    return re.sub(r"[^a-z0-9']", "", w.lower())


def build_pages(words, max_words=3, max_chars=18):
    """returns list of (i, j) index ranges, j exclusive"""
    n = len(words)
    if not n:
        return []
    INF = float("inf")
    best = [INF] * (n + 1)
    prev = [0] * (n + 1)
    best[0] = 0.0
    target = max_words
    for j in range(1, n + 1):
        for i in range(max(0, j - max_words), j):
            seg = words[i:j]
            chars = sum(len(w["word"]) for w in seg) + len(seg) - 1
            if len(seg) > 1 and chars > max_chars:
                continue
            # no sentence end inside the page, no long pause inside the page
            bad = False
            for k in range(len(seg) - 1):
                if re.search(r"[.!?]$", seg[k]["word"]) or seg[k + 1]["start"] - seg[k]["end"] > 0.45:
                    bad = True
                    break
            if bad:
                continue
            cost = 0.6 * (len(seg) - target) ** 2
            last = seg[-1]["word"]
            if j < n:
                if re.search(r"[.!?]$", last):
                    cost -= 3
                elif re.search(r"[,;:]$", last):
                    cost -= 1.5
                elif _norm(last) in WEAK_END and not seg[-1].get("hl"):
                    cost += 4
                gap = words[j]["start"] - seg[-1]["end"]
                if gap > 0.25:
                    cost -= 2
            if len(seg) == 1 and len(seg[0]["word"]) < 6 and not seg[0].get("hl"):
                cost += 1.5
            # a highlighted keyword should not be split from the word right after it if that is also hl
            if j < n and seg[-1].get("hl") and words[j].get("hl"):
                cost += 3
            if best[i] + cost < best[j]:
                best[j] = best[i] + cost
                prev[j] = i
    out, j = [], n
    while j > 0:
        out.append((prev[j], j))
        j = prev[j]
    return out[::-1]
