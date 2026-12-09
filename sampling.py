"""Sampling the library to guide the confidence threshold: sample size and confidence stats.

Split out of CH-VideoScript.py (SPEC-archify-fixes, COUP-a13720440dbf); CH-VideoScript.py
re-imports every name, so existing callers keep working.
"""

from __future__ import annotations

import math
import random
import statistics


def select_random_sample(items: list[dict[str, object]], sample_size: int = 3) -> list[dict[str, object]]:
    """Return a random sample of items for threshold review."""
    if sample_size <= 0:
        return list(items)
    # Ensure we always return a random selection. If sample_size >= len(items)
    # use random.sample with k=len(items) which returns a randomized permutation.
    k = min(sample_size, len(items))
    return random.sample(items, k)


def calculate_cochran_sample_size(
    population_size: int,
    confidence_level: float = 0.95,
    margin_of_error: float = 0.1,
    proportion: float = 0.5,
) -> int:
    """Calculate the Cochran sample size for the given population and confidence interval."""
    if population_size <= 0:
        return 0

    z_scores = {
        0.90: 1.645,
        0.95: 1.96,
        0.99: 2.576,
    }
    z = z_scores.get(confidence_level, 1.96)
    q = 1.0 - proportion
    n0 = (z**2 * proportion * q) / (margin_of_error**2)

    if population_size <= n0:
        corrected = n0 / (1 + ((n0 - 1) / population_size))
    else:
        corrected = n0

    return min(population_size, max(1, math.ceil(corrected)))


def summarize_confidence_statistics(confidence_values: list[int]) -> dict[str, object]:
    """Return descriptive statistics for a list of confidence scores."""
    if not confidence_values:
        return {
            'count': 0,
            'mean': 0.0,
            'median': 0.0,
            'mode': 'n/a',
            'std_dev': 0.0,
            'min': 0,
            'max': 0,
        }

    try:
        mode_value = statistics.mode(confidence_values)
    except statistics.StatisticsError:
        mode_value = 'multiple'

    std_dev = statistics.stdev(confidence_values) if len(confidence_values) > 1 else 0.0
    return {
        'count': len(confidence_values),
        'mean': statistics.mean(confidence_values),
        'median': statistics.median(confidence_values),
        'mode': mode_value,
        'std_dev': std_dev,
        'min': min(confidence_values),
        'max': max(confidence_values),
    }


def print_sample_confidence(sample_items: list[dict[str, object]], population_size: int, sample_size: int) -> None:
    """Print a sample of confidence ratings with statistics for threshold selection."""
    if not sample_items:
        return

    # Collect numeric confidences while ignoring None or invalid values
    confidence_values: list[int] = []
    for item in sample_items:
        try:
            val = item.get('confidence')
            if val is None:
                continue
            confidence_values.append(int(val))
        except (TypeError, ValueError):
            continue

    stats = summarize_confidence_statistics(confidence_values)

    print(f"Sampling {len(sample_items)} of {population_size} rated videos for threshold guidance.")
    print("Cochran sample size estimate for 95% confidence interval used to select the sample.")
    print("Confidence summary:")
    print(f"  Mean confidence: {stats['mean']:.1f}")
    print(f"  Median confidence: {stats['median']:.1f}")
    print(f"  Mode confidence: {stats['mode']}")
    print(f"  Std dev: {stats['std_dev']:.1f}")
    print(f"  Range: {stats['min']} - {stats['max']}")
    print("-" * 70)

    for item in sample_items:
        best_match = item.get("best_match") or {}
        conf = item.get('confidence')
        conf_display = f"{conf}/100" if conf is not None else "N/A"
        print(f"Folder: {item['folder']}")
        print(f"  Query: {item.get('query', '')}")
        print(f"  Best match: {best_match.get('title', 'N/A')}")
        print(f"  Confidence: {conf_display}")
        print(f"  Reason: {best_match.get('reason', 'no reason')}")
        print()
