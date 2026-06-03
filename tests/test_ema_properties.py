"""
Behavioural tests for AdaptiveEMAUpdater.

Each test encodes one property from our design intent. We avoid asserting
exact numbers (those are hyperparameter-dependent) and instead assert
qualitative orderings that should hold for any reasonable hyperparameter
choice.
"""

from __future__ import annotations
import numpy as np

from adaptive_kg.ema import (
    AdaptiveEMAUpdater,
    NodeMemory,
    cosine,
    random_unit_vector,
    perturb_unit_vector,
)


SEED = 42
DIM = 64


def fresh_node(dim: int = DIM) -> NodeMemory:
    return NodeMemory(embedding=np.zeros(dim))


# ---------------------------------------------------------------------------
# Property 1: fast wakeup -- alpha decreases as n_obs grows.
# ---------------------------------------------------------------------------
def test_fast_wakeup():
    upd = AdaptiveEMAUpdater()
    early = upd.base_alpha(n_obs=1)
    mid = upd.base_alpha(n_obs=10)
    late = upd.base_alpha(n_obs=100)
    assert early > mid > late, (early, mid, late)
    # late should approach alpha_min
    assert abs(late - upd.alpha_min) < 0.02
    print(f"  base_alpha @ n=1/10/100: {early:.3f} / {mid:.3f} / {late:.3f}")


# ---------------------------------------------------------------------------
# Property 2: surprise factor
#   - low surprise (consistent noise) -> shrinks alpha
#   - high surprise (real shock) -> boosts alpha
#   - during warmup -> always 1
# ---------------------------------------------------------------------------
def test_surprise_factor():
    upd = AdaptiveEMAUpdater()
    # Past var_ema = 0.05. A new diff_sq of 0.05 means surprise=1 -> factor ~= 1
    f_neutral = upd.surprise_factor(diff_sq=0.05, var_ema=0.05, n_obs=50)
    # diff_sq much smaller: consistent with noise -> shrink
    f_shrink = upd.surprise_factor(diff_sq=0.005, var_ema=0.05, n_obs=50)
    # diff_sq much bigger: shock -> boost
    f_boost = upd.surprise_factor(diff_sq=0.5, var_ema=0.05, n_obs=50)
    # During warmup: always 1
    f_warm = upd.surprise_factor(diff_sq=0.5, var_ema=0.05, n_obs=2)

    assert f_shrink < f_neutral < f_boost, (f_shrink, f_neutral, f_boost)
    assert f_warm == 1.0
    print(
        f"  surprise factor shrink/neutral/boost: "
        f"{f_shrink:.3f} / {f_neutral:.3f} / {f_boost:.3f}; warmup={f_warm}"
    )


# ---------------------------------------------------------------------------
# Property 3: emotion boost increases effective alpha monotonically.
# ---------------------------------------------------------------------------
def test_emotion_boost_monotonic():
    upd = AdaptiveEMAUpdater()
    a0 = upd.effective_alpha(n_obs=20, diff_sq=0.05, var_ema=0.05, emotion=0.0, confidence=1.0)
    a1 = upd.effective_alpha(n_obs=20, diff_sq=0.05, var_ema=0.05, emotion=0.5, confidence=1.0)
    a2 = upd.effective_alpha(n_obs=20, diff_sq=0.05, var_ema=0.05, emotion=1.0, confidence=1.0)
    assert a0 < a1 < a2, (a0, a1, a2)
    print(f"  alpha @ emotion 0/0.5/1: {a0:.3f} / {a1:.3f} / {a2:.3f}")


# ---------------------------------------------------------------------------
# Property 4: confidence acts as a gate -- 0 conf => 0 update.
# ---------------------------------------------------------------------------
def test_confidence_gating():
    rng = np.random.default_rng(SEED)
    upd = AdaptiveEMAUpdater()
    node = fresh_node()
    v_init = random_unit_vector(DIM, rng)
    upd.update(node, v_init)  # seed it

    v_far = -v_init  # opposite direction, max disagreement
    upd.update(node, v_far, confidence=0.0)
    # With conf=0, embedding should be unchanged.
    assert cosine(node.embedding, v_init) > 0.999
    print(f"  conf=0 keeps cos(v, v_init) = {cosine(node.embedding, v_init):.4f}")


# ---------------------------------------------------------------------------
# Property 5: stability -- many observations from a tight cluster converge
# the node embedding close to the cluster center.
# ---------------------------------------------------------------------------
def test_convergence_to_cluster_center():
    rng = np.random.default_rng(SEED)
    upd = AdaptiveEMAUpdater()
    node = fresh_node()

    center = random_unit_vector(DIM, rng)
    n_steps = 200
    for _ in range(n_steps):
        obs = perturb_unit_vector(center, noise_std=0.15, rng=rng)
        upd.update(node, obs)

    cos_to_center = cosine(node.embedding, center)
    print(f"  after {n_steps} obs around center, cos(v, center) = {cos_to_center:.4f}")
    # Should be close to 1 -- noise averages out.
    assert cos_to_center > 0.95, cos_to_center


# ---------------------------------------------------------------------------
# Property 6: drift tracking -- when the input distribution slowly drifts,
# the node embedding should follow it.
# ---------------------------------------------------------------------------
def test_drift_tracking():
    rng = np.random.default_rng(SEED)
    upd = AdaptiveEMAUpdater(tau=20.0)  # slightly longer wakeup to make this fair
    node = fresh_node()

    v_a = random_unit_vector(DIM, rng)
    # Pick v_b that is somewhat different but not opposite.
    v_b = _orthogonalish(v_a, rng)

    # Phase 1: 50 obs around v_a
    for _ in range(50):
        upd.update(node, perturb_unit_vector(v_a, 0.1, rng))
    cos_a_phase1 = cosine(node.embedding, v_a)
    cos_b_phase1 = cosine(node.embedding, v_b)

    # Phase 2: 200 obs around v_b
    for _ in range(200):
        upd.update(node, perturb_unit_vector(v_b, 0.1, rng))
    cos_a_phase2 = cosine(node.embedding, v_a)
    cos_b_phase2 = cosine(node.embedding, v_b)

    print(
        f"  phase1: cos_a={cos_a_phase1:.3f} cos_b={cos_b_phase1:.3f} | "
        f"phase2: cos_a={cos_a_phase2:.3f} cos_b={cos_b_phase2:.3f}"
    )

    # After drift, embedding should be much closer to v_b than to v_a.
    assert cos_b_phase2 > cos_a_phase2
    # And meaningfully closer to v_b than it was in phase 1.
    assert cos_b_phase2 > cos_b_phase1 + 0.2


# ---------------------------------------------------------------------------
# Property 7: outlier robustness -- a single very-distant observation should
# not crash a stable node's embedding.
# ---------------------------------------------------------------------------
def test_outlier_robustness():
    rng = np.random.default_rng(SEED)
    upd = AdaptiveEMAUpdater()
    node = fresh_node()
    center = random_unit_vector(DIM, rng)

    # Build up stable history.
    for _ in range(100):
        upd.update(node, perturb_unit_vector(center, 0.1, rng))

    cos_before = cosine(node.embedding, center)

    # Hit it with one max-disagreement observation.
    upd.update(node, -center)
    cos_after = cosine(node.embedding, center)

    drop = cos_before - cos_after
    print(
        f"  cos before/after outlier: {cos_before:.4f} -> {cos_after:.4f} "
        f"(drop {drop:.4f})"
    )
    # Drop should be small thanks to small base_alpha at high n_obs.
    assert drop < 0.15, drop
    assert cos_after > 0.8, cos_after


# ---------------------------------------------------------------------------
# Property 8: emotional update moves embedding more than a neutral one
# under otherwise identical conditions.
# ---------------------------------------------------------------------------
def test_emotional_update_moves_more():
    rng = np.random.default_rng(SEED)
    upd = AdaptiveEMAUpdater()

    def setup_node():
        node = fresh_node()
        center = random_unit_vector(DIM, rng_local := np.random.default_rng(SEED))
        for _ in range(50):
            upd.update(node, perturb_unit_vector(center, 0.05, rng_local))
        return node, center

    node_neutral, center = setup_node()
    node_emotional, _ = setup_node()

    # New observation in a different direction.
    v_new = _orthogonalish(center, rng)

    upd.update(node_neutral, v_new, emotion=0.0)
    upd.update(node_emotional, v_new, emotion=1.0)

    cos_neutral = cosine(node_neutral.embedding, v_new)
    cos_emotional = cosine(node_emotional.embedding, v_new)

    print(
        f"  cos to v_new after update: neutral={cos_neutral:.4f}, "
        f"emotional={cos_emotional:.4f}"
    )
    assert cos_emotional > cos_neutral


# ---------------------------------------------------------------------------
# helpers
# ---------------------------------------------------------------------------
def _orthogonalish(v: np.ndarray, rng: np.random.Generator) -> np.ndarray:
    """Vector with cos ~0 to v -- not exactly orthogonal but close enough."""
    candidate = rng.standard_normal(v.shape)
    candidate = candidate - np.dot(candidate, v) * v
    n = np.linalg.norm(candidate)
    return candidate / n


# ---------------------------------------------------------------------------
# runner
# ---------------------------------------------------------------------------
def main():
    tests = [
        test_fast_wakeup,
        test_surprise_factor,
        test_emotion_boost_monotonic,
        test_confidence_gating,
        test_convergence_to_cluster_center,
        test_drift_tracking,
        test_outlier_robustness,
        test_emotional_update_moves_more,
    ]
    failed = []
    for t in tests:
        name = t.__name__
        print(f"\n[{name}]")
        try:
            t()
            print(f"  PASS")
        except AssertionError as e:
            print(f"  FAIL: {e}")
            failed.append(name)
        except Exception as e:
            print(f"  ERROR: {type(e).__name__}: {e}")
            failed.append(name)
    print("\n" + "=" * 60)
    if failed:
        print(f"FAILED ({len(failed)}/{len(tests)}): {failed}")
        raise SystemExit(1)
    else:
        print(f"ALL PASS ({len(tests)} tests)")


if __name__ == "__main__":
    main()
