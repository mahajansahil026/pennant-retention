"""Explain both classifiers on the probability scale using the frozen training population."""

import json
from itertools import permutations

import numpy as np


def explain(model, background, samples):
    # Each coalition fixes some inputs at the subscriber's values, averaging over
    # the joint training distribution of the others. Always derive change again.
    reference = float(model.predict_proba(background)[:, 1].mean())
    scores = model.predict_proba(samples)[:, 1]
    values = {0: reference, 7: scores}
    for mask in range(1, 7):
        mixed = np.where(
            [mask & 1, mask & 2, mask & 4],
            samples[:, None, :3],
            background[None, :, :3],
        ).reshape(-1, 3)
        features = np.column_stack((mixed, mixed[:, 2] - mixed[:, 1]))
        predictions = model.predict_proba(features)[:, 1]
        values[mask] = predictions.reshape(len(samples), len(background)).mean(axis=1)

    # Exact Shapley contributions over all six orders of the three underlying inputs.
    impacts = np.zeros((len(samples), 3))
    for order in permutations(range(3)):
        mask = 0
        for index in order:
            with_feature = mask | (1 << index)
            impacts[:, index] += (values[with_feature] - values[mask]) / 6
            mask = with_feature
    np.testing.assert_allclose(reference + impacts.sum(axis=1), scores, atol=1e-10, rtol=0)
    return reference, impacts


def save_explanations(path, models, history, test_rows):
    background = np.array([row.features for row in history])
    samples = np.array([row.features for row in test_rows])
    result = {}
    for name, model in models.items():
        reference, impacts = explain(model, background, samples)
        by_date = {}
        for row, impact in zip(test_rows, impacts):
            by_date.setdefault(str(row.day), {})[row.subscriber] = impact.tolist()
        result[name] = {"reference": reference, "impacts": by_date}
    path.write_text(json.dumps(result, allow_nan=False), encoding="utf-8")
