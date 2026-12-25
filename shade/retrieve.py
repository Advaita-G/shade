"""Small BM25 search over past cases. Local, no dependencies."""

import math
import re
from collections import Counter

TOKEN = re.compile(r"[a-z0-9]{2,}")
STOP = set(
    "the and for you this that with are was but not have from your can will just like make it's its "
    "into then them they what when also all any our out use one get its".split()
)


def tokens(text):
    return [t for t in TOKEN.findall((text or "").lower()) if t not in STOP]


class BM25:
    def __init__(self, docs, k1=1.4, b=0.75):
        self.docs = [Counter(tokens(d)) for d in docs]
        self.lens = [sum(d.values()) for d in self.docs]
        self.avg = (sum(self.lens) / len(self.lens)) if self.lens else 0
        self.k1, self.b = k1, b
        df = Counter()
        for d in self.docs:
            df.update(d.keys())
        n = len(self.docs)
        self.idf = {t: math.log(1 + (n - f + 0.5) / (f + 0.5)) for t, f in df.items()}

    def scores(self, query):
        q = tokens(query)
        out = []
        for d, ln in zip(self.docs, self.lens):
            s = 0.0
            for t in q:
                f = d.get(t)
                if f:
                    s += (
                        self.idf[t]
                        * f
                        * (self.k1 + 1)
                        / (f + self.k1 * (1 - self.b + self.b * ln / (self.avg or 1)))
                    )
            out.append(s)
        return out

    def top(self, query, k=8):
        s = self.scores(query)
        order = sorted(range(len(s)), key=lambda i: -s[i])
        return [i for i in order[:k] if s[i] > 0]


def case_text(c):
    return f"{c.get('request', '')}\n{c.get('files', '')}\n{(c.get('diff') or '')[:2000]}\n{(c.get('final') or '')[:500]}"
