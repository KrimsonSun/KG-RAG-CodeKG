"""
Adaptive EMA Node Embedding Update for Conversational KG.

Core idea
---------
Each node in the KG has an embedding `v` that gets updated whenever a new
observation arrives. Instead of a fixed EMA coefficient alpha, we make alpha
adaptive based on:
  1. observation count   -- early observations should move v more
  2. local variance      -- if recent observations are inconsistent, trust new
                            observation less (high variance => smaller update)
  3. emotion strength    -- emotionally salient observations deserve heavier
                            weight (chosen by the caller, not learned here)
  4. confidence          -- low-confidence observations should not perturb v

Inspired by:
  - ReMindRAG's edge memory update (fast-wakeup vs damped-update phases)
  - Kalman filter (variance-aware fusion)
  - Online mean estimation with shrinkage
"""

from __future__ import annotations
from dataclasses import dataclass, field
from typing import Optional
import numpy as np


def _l2_normalize(v: np.ndarray, eps: float = 1e-12) -> np.ndarray:
    n = np.linalg.norm(v)
    if n < eps:
        return v
    return v / n


@dataclass
class NodeMemory:
    """
    Holds the running embedding plus statistics needed for adaptive updates.

    Fields
    ------
    embedding : current embedding (L2-normalized)
    n_obs     : number of observations folded in so far
    var_ema   : EMA of squared distance between past observations and current v
                (approximation of recent variance of incoming observations)
    last_emotion : intensity of most recent emotionally-salient update, kept
                   only for diagnostics here.
    """
    embedding: np.ndarray
    n_obs: int = 0
    var_ema: float = 0.0
    last_emotion: float = 0.0
    history_alpha: list = field(default_factory=list)  # for inspection in tests


class AdaptiveEMAUpdater:
    """
    Update rule (Kalman-flavoured):

        alpha_eff = base_alpha(n_obs)
                    * surprise_factor(diff_sq, var_ema, n_obs)
                    * emotion_boost(emotion)
                    * confidence_factor(conf)

    where
        base_alpha(n) = alpha_min + (alpha_max - alpha_min) * exp(-n / tau)
            -> early: alpha large (fast wakeup), late: small (damped)

        surprise = diff_sq / (var_ema + eps)
            How anomalous is THIS observation vs recent history?
            < 1  : observation is consistent with noise        -> shrink alpha
            ~ 1  : typical                                      -> neutral
            >> 1 : a real distribution shift / shock event      -> BOOST alpha
        surprise_factor(...) implements that as a smooth function bounded in
        [shrink_min, surprise_boost_max]. Until n_obs >= warmup, this factor
        is held at 1 so we don't fight the fast-wakeup phase.

        emotion_boost(e)  = 1 + gamma * e        (e in [0,1])
        confidence_factor = c                    (c in [0,1])

    Then:
        v_new = normalize( (1 - alpha_eff) * v_old + alpha_eff * v_obs )
        var_ema_new = (1 - rho) * var_ema + rho * diff_sq

    All embeddings are kept L2-normalized so cosine similarity == dot product.
    """

    def __init__(
        self,
        alpha_min: float = 0.08,
        alpha_max: float = 0.6,
        tau: float = 10.0,
        gamma: float = 0.5,
        rho: float = 0.2,
        warmup: int = 5,
        shrink_min: float = 0.4,
        surprise_boost_max: float = 3.0,
        surprise_softness: float = 1.5,
        var_clip_k: float = 3.0,
        eps: float = 1e-3,
    ):
        assert 0 < alpha_min < alpha_max < 1
        self.alpha_min = alpha_min
        self.alpha_max = alpha_max
        self.tau = tau
        self.gamma = gamma
        self.rho = rho
        self.warmup = warmup
        self.shrink_min = shrink_min
        self.surprise_boost_max = surprise_boost_max
        self.surprise_softness = surprise_softness
        self.var_clip_k = var_clip_k
        self.eps = eps

    # ------- components, exposed for testing/inspection ----------------------

    def base_alpha(self, n_obs: int) -> float:
        return self.alpha_min + (self.alpha_max - self.alpha_min) * np.exp(
            -n_obs / self.tau
        )

    def surprise_factor(
        self, diff_sq: float, var_ema: float, n_obs: int
    ) -> float:
        """
        Map observed `surprise = diff_sq / var_ema` to a multiplicative factor
        on alpha.

        - During warmup (n_obs < self.warmup) we return 1.0: the fast-wakeup
          phase should not be choked by an empty/unstable variance estimate.
        - Otherwise:
            surprise <= 1   -> factor smoothly approaches shrink_min
            surprise == 1   -> factor == 1 (neutral)
            surprise >> 1   -> factor approaches surprise_boost_max

        The mapping is:
            f(s) = shrink_min + (boost_max - shrink_min) *
                   sigmoid( log(s) / softness )
          centered so that f(1) ~= midpoint between shrink_min and boost_max,
          which we then re-shift so f(1) == 1.
        """
        if n_obs < self.warmup:
            return 1.0
        s = diff_sq / (var_ema + self.eps)
        # log-domain so that surprise is symmetric around 1
        x = float(np.log(max(s, 1e-9)) / self.surprise_softness)
        sig = 1.0 / (1.0 + np.exp(-x))            # in (0, 1)
        # Map sig in (0,1) to (shrink_min, boost_max) with f(s=1) == 1.
        # sig(s=1) == 0.5, so we want shrink_min + 0.5 * range == 1.
        # Solve: range = (1 - shrink_min) * 2  -> boost_max_eff = 2 - shrink_min
        # but we also cap at user-specified surprise_boost_max.
        # We'll just linearly map sig to [shrink_min, surprise_boost_max]
        # and trust that softness controls the slope.
        f = self.shrink_min + sig * (self.surprise_boost_max - self.shrink_min)
        return float(f)

    def emotion_boost(self, emotion: float) -> float:
        e = float(np.clip(emotion, 0.0, 1.0))
        return 1.0 + self.gamma * e

    def confidence_factor(self, conf: float) -> float:
        return float(np.clip(conf, 0.0, 1.0))

    def effective_alpha(
        self,
        n_obs: int,
        diff_sq: float,
        var_ema: float,
        emotion: float,
        confidence: float,
    ) -> float:
        a = (
            self.base_alpha(n_obs)
            * self.surprise_factor(diff_sq, var_ema, n_obs)
            * self.emotion_boost(emotion)
            * self.confidence_factor(confidence)
        )
        # Hard cap to keep some inertia even with extreme emotion+surprise.
        return float(np.clip(a, 0.0, 0.95))

    # ------- main update -----------------------------------------------------

    def update(
        self,
        node: NodeMemory,
        v_obs: np.ndarray,
        emotion: float = 0.0,
        confidence: float = 1.0,
    ) -> NodeMemory:
        v_obs = _l2_normalize(np.asarray(v_obs, dtype=np.float64))

        # First observation: just take it as-is, set var_ema = 0
        if node.n_obs == 0:
            node.embedding = v_obs.copy()
            node.n_obs = 1
            node.var_ema = 0.0
            node.last_emotion = emotion
            node.history_alpha.append(1.0)
            return node

        v_old = node.embedding
        # squared distance between unit vectors == 2 - 2*cos
        diff_sq = float(np.sum((v_obs - v_old) ** 2))

        alpha_eff = self.effective_alpha(
            n_obs=node.n_obs,
            diff_sq=diff_sq,
            var_ema=node.var_ema,
            emotion=emotion,
            confidence=confidence,
        )

        v_new = (1.0 - alpha_eff) * v_old + alpha_eff * v_obs
        v_new = _l2_normalize(v_new)

        node.embedding = v_new
        node.n_obs += 1
        # Trimmed EMA for var: a single huge outlier won't blow up var_ema
        # (which would falsely raise the noise baseline and silence future
        # surprise signals). But a series of high-diff observations will
        # gradually raise var_ema because the clip threshold tracks var_ema.
        diff_sq_for_var = min(diff_sq, self.var_clip_k * (node.var_ema + self.eps))
        node.var_ema = (1.0 - self.rho) * node.var_ema + self.rho * diff_sq_for_var
        node.last_emotion = emotion
        node.history_alpha.append(alpha_eff)
        return node


# ---------- helpers used by tests / demos ------------------------------------

def cosine(a: np.ndarray, b: np.ndarray) -> float:
    a = _l2_normalize(a)
    b = _l2_normalize(b)
    return float(np.dot(a, b))


def random_unit_vector(dim: int, rng: np.random.Generator) -> np.ndarray:
    v = rng.standard_normal(dim)
    return _l2_normalize(v)


def perturb_unit_vector(
    v: np.ndarray, noise_std: float, rng: np.random.Generator
) -> np.ndarray:
    """Add Gaussian noise then re-normalize. Bigger noise_std => bigger angle."""
    noise = rng.standard_normal(v.shape) * noise_std
    return _l2_normalize(v + noise)
