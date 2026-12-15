from .gate import Gate


def run(events, upto=None):
    g = Gate()
    results = [g.apply(e) for e in events]
    return g, results
