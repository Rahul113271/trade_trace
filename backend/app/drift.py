"""Unlabelled distribution monitoring, not proof of predictive accuracy."""

import numpy as np


def reference_profile(x, names):
    profile = {}
    for i, name in enumerate(names):
        edges = np.unique(np.quantile(x[:, i], np.linspace(0, 1, 11)))
        if len(edges) < 2:
            edges = np.array([edges[0] - 0.5, edges[0] + 0.5])
        bins = np.r_[-np.inf, edges[1:-1], np.inf]
        counts = np.histogram(x[:, i], bins=bins)[0]
        profile[name] = {'edges': edges.tolist(), 'fractions': (counts / counts.sum()).tolist()}
    return profile


def check_drift(x, names, profile, min_rows=100):
    if len(x) < min_rows:
        return {'status': 'insufficient_sample', 'rows': len(x), 'minimum_rows': min_rows}
    if not np.isfinite(x).all():
        raise ValueError('Non-finite drift inputs')
    results = {}
    for i, name in enumerate(names):
        reference = profile[name]
        bins = np.r_[-np.inf, reference['edges'][1:-1], np.inf]
        actual = np.histogram(x[:, i], bins=bins)[0] / len(x)
        expected = np.asarray(reference['fractions'])
        a = np.maximum(actual, 1e-6)
        e = np.maximum(expected, 1e-6)
        psi = float(np.sum((a - e) * np.log(a / e)))
        results[name] = {'psi': psi, 'alert': psi > 0.2}
    return {
        'status': 'alert' if any(v['alert'] for v in results.values()) else 'ok',
        'rows': len(x),
        'features': results,
        'threshold': 0.2,
        'note': 'Heuristic distribution shift; not a model accuracy test.',
    }
