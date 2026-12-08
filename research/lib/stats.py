"""Honest statistics for event studies.

- block_bootstrap: circular block bootstrap over CALENDAR MONTHS. Events in the same month move together, so months
  (in order, wrapping around) are resampled in blocks; the statistic is recomputed on the events of the drawn months.
- permutation_test: difference in means, labels shuffled.
- sign_test: two-sided exact binomial test on the number of positives.
- without_best: the mean after dropping the k best events."""
import math, random
import numpy as np


def block_bootstrap(values, months, stat=np.mean, n=10_000, block=3, seed=0, ci=0.95):
    """values: per-event numbers; months: per-event 'YYYY-MM'. Returns (estimate, lo, hi). Months with no events
    between the first and last month count as empty blocks (they keep the calendar's spacing)."""
    values, months = np.asarray(values, float), list(months)
    if len(values) == 0:
        raise ValueError("no events")
    ms = sorted(set(months))
    y0, m0 = map(int, ms[0].split("-")); y1, m1 = map(int, ms[-1].split("-"))
    cal = [f"{y:04d}-{m:02d}" for y in range(y0, y1 + 1) for m in range(1, 13) if (y, m) >= (y0, m0) and (y, m) <= (y1, m1)]
    by = {m: values[[i for i, x in enumerate(months) if x == m]] for m in cal}
    rng, M = random.Random(seed), len(cal)
    k = max(1, math.ceil(M / block))
    stats_ = []
    for _ in range(n):
        picked = []
        for _ in range(k):
            s = rng.randrange(M)
            picked += [cal[(s + j) % M] for j in range(block)]
        vals = np.concatenate([by[m] for m in picked[:max(M, 1)]])
        if len(vals):
            stats_.append(stat(vals))
    a = (1 - ci) / 2
    return float(stat(values)), float(np.quantile(stats_, a)), float(np.quantile(stats_, 1 - a))


def permutation_test(a, b, n=10_000, seed=0):
    """Two-sided p-value for mean(a) - mean(b)."""
    a, b = np.asarray(a, float), np.asarray(b, float)
    obs = a.mean() - b.mean()
    pool, na = np.concatenate([a, b]), len(a)
    rng = np.random.default_rng(seed)
    hits = 0
    for _ in range(n):
        rng.shuffle(pool)
        if abs(pool[:na].mean() - pool[na:].mean()) >= abs(obs) - 1e-12:
            hits += 1
    return float(obs), (hits + 1) / (n + 1)


def sign_test(values):
    """(positives, n, two-sided p). Zeros are dropped."""
    v = [x for x in values if x != 0]
    n, k = len(v), sum(1 for x in v if x > 0)
    if n == 0:
        return 0, 0, 1.0
    tail = sum(math.comb(n, i) for i in range(0, min(k, n - k) + 1)) / 2 ** n
    return k, n, min(1.0, 2 * tail)


def without_best(values, k=2):
    v = sorted(values)
    return float(np.mean(v[:-k])) if len(v) > k else float("nan")


def month_calendar(months):
    """Every 'YYYY-MM' from the first to the last month given, in order."""
    ms = sorted(set(months))
    y0, m0 = map(int, ms[0].split("-")); y1, m1 = map(int, ms[-1].split("-"))
    return [f"{y:04d}-{m:02d}" for y in range(y0, y1 + 1) for m in range(1, 13) if (y0, m0) <= (y, m) <= (y1, m1)]


def block_bootstrap_p(values, months, n=10_000, block=3, seed=0, ci=0.95, calendar=None):
    """Vectorised twin of block_bootstrap for the mean: the same circular blocks of calendar months (k = ceil(M/block)
    blocks of `block` consecutive months, wrapping, truncated to M months), the mean recomputed on the drawn months'
    values. Returns (estimate, lo, hi, p) with p = share of resamples whose mean is <= 0 (one-sided, for a predicted
    positive). Resamples that draw no values are dropped, as in block_bootstrap. `calendar` fixes the month list
    (e.g. a whole segment, so empty months keep their place)."""
    values = np.asarray(values, float)
    if len(values) == 0:
        raise ValueError("no values")
    cal = calendar or month_calendar(months)
    pos = {m: i for i, m in enumerate(cal)}
    M = len(cal)
    sums, cnts = np.zeros(M), np.zeros(M)
    idx = np.array([pos[m] for m in months])
    np.add.at(sums, idx, values); np.add.at(cnts, idx, 1)
    k = max(1, math.ceil(M / block))
    rng = np.random.default_rng(seed)
    starts = rng.integers(0, M, size=(n, k))
    picked = ((starts[:, :, None] + np.arange(block)[None, None, :]) % M).reshape(n, k * block)[:, :M]
    s, c = sums[picked].sum(1), cnts[picked].sum(1)
    ok = c > 0
    means = s[ok] / c[ok]
    a = (1 - ci) / 2
    return float(values.mean()), float(np.quantile(means, a)), float(np.quantile(means, 1 - a)), float((means <= 0).mean())


# ---------------------------------------------------------------------------------------------------------------------
# M-001b fix 1, section 2 (DRAFT, 2026-12-07): small-sample p for the circular block bootstrap.
# Not registered yet and not called by any registered script. block_bootstrap_p above is unchanged.
# ---------------------------------------------------------------------------------------------------------------------
def _betacf(a, b, x):
    """Continued fraction for the regularised incomplete beta (modified Lentz)."""
    tiny = 1e-300
    qab, qap, qam = a + b, a + 1.0, a - 1.0
    c, d = 1.0, 1.0 - qab * x / qap
    d = 1.0 / (d if abs(d) > tiny else tiny)
    h = d
    for m in range(1, 500):
        m2 = 2 * m
        aa = m * (b - m) * x / ((qam + m2) * (a + m2))
        d = 1.0 + aa * d; d = 1.0 / (d if abs(d) > tiny else tiny)
        c = 1.0 + aa / c; c = c if abs(c) > tiny else tiny
        h *= d * c
        aa = -(a + m) * (qab + m) * x / ((a + m2) * (qap + m2))
        d = 1.0 + aa * d; d = 1.0 / (d if abs(d) > tiny else tiny)
        c = 1.0 + aa / c; c = c if abs(c) > tiny else tiny
        delta = d * c
        h *= delta
        if abs(delta - 1.0) < 1e-14:
            break
    return h


def _ibeta(a, b, x):
    """Regularised incomplete beta I_x(a, b)."""
    if x <= 0.0:
        return 0.0
    if x >= 1.0:
        return 1.0
    lbt = math.lgamma(a + b) - math.lgamma(a) - math.lgamma(b) + a * math.log(x) + b * math.log1p(-x)
    if x < (a + 1.0) / (a + b + 2.0):
        return math.exp(lbt) * _betacf(a, b, x) / a
    return 1.0 - math.exp(lbt) * _betacf(b, a, 1.0 - x) / b


def t_sf(t, df):
    """P(T > t) for Student's t with df degrees of freedom (df may be fractional; no scipy)."""
    if df <= 0:
        raise ValueError("df must be positive")
    if math.isinf(t):
        return 0.0 if t > 0 else 1.0
    tail = 0.5 * _ibeta(df / 2.0, 0.5, df / (df + t * t))
    return tail if t >= 0 else 1.0 - tail


def t_ppf(q, df):
    """The t value with P(T <= t) = q (bisection on t_sf)."""
    if not 0.0 < q < 1.0:
        raise ValueError("q must be in (0, 1)")
    lo, hi = -1e6, 1e6
    for _ in range(200):
        mid = (lo + hi) / 2.0
        if 1.0 - t_sf(mid, df) < q:
            lo = mid
        else:
            hi = mid
    return (lo + hi) / 2.0


MIN_BLOCKS = 4                      # fix 1 section 2: fewer blocks = "too short", the test cannot pass


def block_bootstrap_t(values, months, block, n=10_000, seed=0, ci=0.95, calendar=None, side="greater"):
    """Fix 1 section 2 (rev 2). The same circular calendar-month block resamples as block_bootstrap_p (same seed, same
    draws), then a small-sample p. Cut the calendar into consecutive `block`-month blocks from its first month; k = the
    number of those blocks that hold at least one value (at most ceil(M / block); sparse samples get fewer). With
    se_boot the standard deviation of the resampled means,
        t = estimate / (se_boot * sqrt(k / (k - 1))),  p = P(T(k - 1) > t)  (side 'greater'; P(T(k - 1) < t) for 'less'),
        interval = estimate +/- t(k - 1; 1 - (1 - ci) / 2) * se_boot * sqrt(k / (k - 1)).
    `block` has no default: the caller states it. One block gives no p (ValueError). k < MIN_BLOCKS is returned with
    too_short=True and can_pass=False. The percentile p and interval are returned beside it (reported, never a
    condition)."""
    if side not in ("greater", "less"):
        raise ValueError("side must be 'greater' or 'less'")
    values = np.asarray(values, float)
    if len(values) == 0:
        raise ValueError("no values")
    cal = calendar or month_calendar(months)
    pos = {m: i for i, m in enumerate(cal)}
    M = len(cal)
    k_draw = max(1, math.ceil(M / block))                          # blocks drawn per resample (as block_bootstrap_p)
    sums, cnts = np.zeros(M), np.zeros(M)
    idx = np.array([pos[m] for m in months])
    np.add.at(sums, idx, values); np.add.at(cnts, idx, 1)
    k = int(len(set((idx // block).tolist())))                      # fixed blocks from the first month holding values
    if k < 2:
        raise ValueError(f"values in one {block}-month block ({M} calendar month(s)): no p")
    rng = np.random.default_rng(seed)                              # identical draws to block_bootstrap_p
    starts = rng.integers(0, M, size=(n, k_draw))
    picked = ((starts[:, :, None] + np.arange(block)[None, None, :]) % M).reshape(n, k_draw * block)[:, :M]
    s, c = sums[picked].sum(1), cnts[picked].sum(1)
    ok = c > 0
    means = s[ok] / c[ok]
    est = float(values.mean())
    se = float(means.std(ddof=1))
    a = (1 - ci) / 2
    df = k - 1
    scale = se * math.sqrt(k / (k - 1))
    if scale > 0:
        t = est / scale
        p = t_sf(t, df) if side == "greater" else 1.0 - t_sf(t, df)
        half = t_ppf(1 - a, df) * scale
        lo, hi = est - half, est + half
    else:                                                           # every resample equal: no spread, no inference
        t, p, lo, hi = float("nan"), float("nan"), float("nan"), float("nan")
    p_pct = float((means <= 0).mean()) if side == "greater" else float((means >= 0).mean())
    too_short = k < MIN_BLOCKS
    return {"est": est, "se_boot": se, "k": k, "k_draw": k_draw, "df": df, "months": M, "block": block, "t": t, "p": p, "lo": lo,
            "hi": hi, "p_percentile": p_pct, "pct_lo": float(np.quantile(means, a)),
            "pct_hi": float(np.quantile(means, 1 - a)), "too_short": too_short,
            "can_pass": (not too_short) and not math.isnan(p), "resamples": int(ok.sum())}


def block_means_t(values, months, block, calendar=None, side="greater"):
    """Cross-check for fix 1 section 2 (reported, never a condition): group t-test on the means of fixed consecutive
    `block`-month calendar blocks (Ibragimov and Mueller, 2010), each block one equally weighted estimate, empty blocks
    dropped, df = blocks - 1. Needs at least 2 non-empty blocks."""
    values = np.asarray(values, float)
    cal = calendar or month_calendar(months)
    pos = {m: i for i, m in enumerate(cal)}
    g = np.array([pos[m] // block for m in months])
    groups = [values[g == b].mean() for b in sorted(set(g.tolist()))]
    q = len(groups)
    if q < 2:
        raise ValueError("fewer than 2 non-empty blocks")
    gm, sd = float(np.mean(groups)), float(np.std(groups, ddof=1))
    t = gm / (sd / math.sqrt(q)) if sd > 0 else float("nan")
    p = (t_sf(t, q - 1) if side == "greater" else 1.0 - t_sf(t, q - 1)) if sd > 0 else float("nan")
    return {"est": gm, "blocks": q, "df": q - 1, "t": t, "p": p}
