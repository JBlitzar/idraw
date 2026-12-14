from dataclasses import dataclass

import numpy as np
from scipy import sparse
from scipy.sparse.linalg import spsolve

# Distances below are fractions of the usable lens radius.
FIRST_WINDOW = 0.25  # horizontal search radius on the first pass
COLUMN_0_WINDOW = 0.65  # first pass, column-0 edges, before the row-start offset is known
ROW_WINDOW = 0.4  # vertical search radius on the first pass; rows can land ~1/10 lens off
WINDOW = 0.15  # search radius around the fitted prediction on later passes
AGREEMENT = 0.06  # vertical matches between two rows must agree on the row offset this closely
STEP_AGREEMENT = 0.15
RESIDUAL_LIMIT = 0.02
MAX_STEP = 1.4  # 70% of the usable lens diameter, i.e. under 30% overlap
BACKLASH_SIGMA = 10  # effectively free; only keeps the fit solvable when no column-0 edge matched
ROW_SIGMA = 0.3
COLUMN_SIGMA = 0.3  # the X axis does not travel straight, so every row shares a per-column offset
COLUMN_0_SIGMA = 0.3
SLOP_SIGMA = 0.05
SCORE_SCALE = 20  # a typical peak score, in noise sigmas, for a ~1 px match
MIN_STEP_SUPPORT = 0.25  # fraction of pairs that must agree on the initial grid step
CAMERA_FIXED = 0.5  # a shift whose support along the other axis exceeds this fraction of its own is camera-fixed
MAX_SKEW_DEG = 5
MAX_SCALE_RATIO = 1.2
HINT = "check overlap (use a smaller pitch) and focus"


@dataclass
class Fit:
    step_x: np.ndarray
    step_y: np.ndarray
    column_0: np.ndarray  # (rows, 2) offset of each row's first tile, backlash included
    row_offsets: np.ndarray  # (rows, 2)
    column_offsets: np.ndarray  # (cols, 2)
    slop: np.ndarray  # (tiles, 2)
    positions: np.ndarray  # (tiles, 2) camera pixels; shift from tile i to j is positions[i] - positions[j]
    shifts: np.ndarray  # (edges, 3) chosen (dx, dy, score), NaN where none
    accepted: np.ndarray


def grid_edges(cols, rows):
    horizontal = [(r * cols + c, r * cols + c + 1) for r in range(rows) for c in range(cols - 1)]
    vertical = [(r * cols + c, (r + 1) * cols + c) for r in range(rows - 1) for c in range(cols)]
    return np.array(horizontal + vertical)


def layout(cols, rows):
    """Sparse map from unknowns to tile coordinates (row 2k+d is tile k, axis d), plus prior sigmas.

    Unknowns: step_x, step_y, backlash, then per row: offset and column-0 deviation, then per column offset, then per tile slop.
    """
    n = cols * rows
    row_at, column_0_at, column_at = 6, 6 + 2 * rows, 6 + 4 * rows
    slop_at = column_at + 2 * cols
    k = np.arange(n)
    col, row, first = k % cols, k // cols, k % cols == 0
    outs, unknowns, values = [], [], []

    def add(out, unknown, value):
        outs.append(out)
        unknowns.append(np.broadcast_to(unknown, out.shape))
        values.append(np.broadcast_to(value, out.shape).astype(float))

    for d in range(2):
        out = 2 * k + d
        add(out, d, col)
        add(out, 2 + d, row)
        add(out[first], 4 + d, 1)
        add(out, row_at + 2 * row + d, 1)
        add(out[first], column_0_at + 2 * row[first] + d, 1)
        add(out, column_at + 2 * col + d, 1)
        add(out, slop_at + 2 * k + d, 1)
    entries = (np.concatenate(values), (np.concatenate(outs), np.concatenate(unknowns)))
    design = sparse.csr_matrix(entries, shape=(2 * n, slop_at + 2 * n))
    sigmas = np.full(design.shape[1], np.inf)
    sigmas[4:6] = BACKLASH_SIGMA
    sigmas[row_at:column_0_at] = ROW_SIGMA
    sigmas[column_0_at:column_at] = COLUMN_0_SIGMA
    sigmas[column_at:slop_at] = COLUMN_SIGMA
    sigmas[slop_at:] = SLOP_SIGMA
    return design, sigmas, (row_at, column_0_at, column_at, slop_at)


def fit_unknowns(design, sigmas, edges, measured, active, radius):
    used = np.flatnonzero(active)
    weight = np.repeat(np.clip(measured[used, 2] / SCORE_SCALE, 0.25, 2), 2)
    rows = np.arange(2 * len(used))
    axis = np.tile([0, 1], len(used))
    first, second = 2 * np.repeat(edges[used, 0], 2) + axis, 2 * np.repeat(edges[used, 1], 2) + axis
    difference = sparse.csr_matrix(
        (np.concatenate([weight, -weight]), (np.concatenate([rows, rows]), np.concatenate([first, second]))),
        shape=(len(rows), design.shape[0]),
    )
    regularized = np.flatnonzero(np.isfinite(sigmas))
    prior = sparse.csr_matrix(
        (1 / (sigmas[regularized] * radius), (np.arange(len(regularized)), regularized)),
        shape=(len(regularized), design.shape[1]),
    )
    matrix = sparse.vstack([difference @ design, prior]).tocsr()
    target = np.concatenate([weight * measured[used, :2].ravel(), np.zeros(len(regularized))])
    return spsolve((matrix.T @ matrix).tocsc(), matrix.T @ target)


def consensus(points, scores, tolerance, chunk=256):
    """Index of each edge's chosen candidate (-1 if none) in the largest set of edges agreeing within tolerance.

    points is (edges, candidates, 2); scores is (edges, candidates), NaN for no candidate.
    """
    valid = np.isfinite(scores)
    strength = np.where(valid, scores, 0)
    centers = points[valid]
    best_key, best = (0, 0.0), None
    for start in range(0, len(centers), chunk):
        offset = points[None] - centers[start:start + chunk, None, None]
        within = valid & (np.hypot(offset[..., 0], offset[..., 1]) < tolerance)
        support = within.any(axis=2).sum(axis=1)
        total = np.where(within, strength, 0).max(axis=2).sum(axis=1)
        k = np.lexsort((total, support))[-1]
        if (support[k], total[k]) > best_key:
            best_key, best = (support[k], total[k]), within[k]
    choice = np.full(len(points), -1)
    if best is not None:
        has = best.any(axis=1)
        choice[has] = np.argmax(np.where(best, strength, -np.inf), axis=1)[has]
    return choice


def support(candidates, centers, tolerance, chunk=256):
    """Number of edges with a candidate within tolerance of each center."""
    valid = np.isfinite(candidates[..., 2])
    counts = [np.zeros(0, int)]
    for start in range(0, len(centers), chunk):
        offset = candidates[None, ..., :2] - centers[start:start + chunk, None, None]
        counts.append((valid & (np.hypot(offset[..., 0], offset[..., 1]) < tolerance)).any(axis=2).sum(axis=1))
    return np.concatenate(counts)


def drop_camera_fixed(edges, candidates, radius):
    """Blanks candidates that pairs along the other axis share about as often; the stage cannot step the same way along both."""
    horizontal = edges[:, 1] == edges[:, 0] + 1
    tolerance = STEP_AGREEMENT * radius
    kept = candidates.copy()
    for own, other in [(horizontal, ~horizontal), (~horizontal, horizontal)]:
        chosen = candidates[own]
        valid = np.isfinite(chosen[..., 2])
        points = chosen[valid][:, :2]
        same = support(chosen, points, tolerance) / len(chosen)
        across = support(candidates[other], points, tolerance) / max(other.sum(), 1)
        fixed = np.zeros(valid.shape, bool)
        fixed[valid] = across > CAMERA_FIXED * same
        kept[np.flatnonzero(own)[np.nonzero(fixed)[0]], np.nonzero(fixed)[1]] = np.nan
    return kept


def initial_step(edges, candidates, cols, horizontal, radius):
    first, second = edges.T
    pick = (second == first + 1) == horizontal
    if horizontal:
        pick &= first % cols != 0
    chosen = candidates[pick]
    choice = consensus(chosen[..., :2], chosen[..., 2], STEP_AGREEMENT * radius)
    agreeing = np.flatnonzero(choice >= 0)
    pairs = np.isfinite(chosen[..., 2]).any(axis=1).sum()
    if len(agreeing) < max(2, MIN_STEP_SUPPORT * pairs):
        direction = "X" if horizontal else "Y"
        raise ValueError(f"Only {len(agreeing)} of {pairs} {direction} pairs agree on a grid step; {HINT}")
    return -np.median(chosen[agreeing, choice[agreeing], :2], axis=0)


def check_plausible(step_x, step_y):
    lengths = np.linalg.norm(step_x), np.linalg.norm(step_y)
    skew = np.degrees(np.arcsin(abs(step_x[0] * step_y[1] - step_x[1] * step_y[0]) / lengths[0] / lengths[1]))
    if 90 - skew > MAX_SKEW_DEG or max(lengths) / min(lengths) > MAX_SCALE_RATIO:
        raise ValueError(f"Implausible grid fit (steps {step_x.round(1)}, {step_y.round(1)} px); {HINT}")


def select_shifts(edges, candidates, positions, cols, radius, first_pass):
    first, second = edges.T
    horizontal = second == first + 1
    window = np.full(len(edges), WINDOW)
    if first_pass:
        window = np.where(horizontal, np.where(first % cols == 0, COLUMN_0_WINDOW, FIRST_WINDOW), ROW_WINDOW)
    residual = candidates[..., :2] - (positions[first] - positions[second])[:, None]
    near = np.hypot(residual[..., 0], residual[..., 1]) < window[:, None] * radius
    scores = np.where(near, candidates[..., 2], np.nan)
    measured = np.full((len(edges), 3), np.nan)
    found = np.flatnonzero(horizontal & np.isfinite(scores).any(axis=1))
    measured[found] = candidates[found, np.nanargmax(scores[found], axis=1)]
    for row in np.unique(first[~horizontal] // cols):
        pair = np.flatnonzero(~horizontal & (first // cols == row))
        choice = consensus(residual[pair], scores[pair], AGREEMENT * radius)
        agreeing = choice >= 0
        if agreeing.sum() >= 2:
            measured[pair[agreeing]] = candidates[pair[agreeing], choice[agreeing]]
    return measured


def reject_outliers(edges, measured, active, positions, radius):
    """Drops the worst over-limit match around each tile; returns False when every match fits."""
    error = positions[edges[:, 0]] - positions[edges[:, 1]] - measured[:, :2]
    residual = np.where(active, np.hypot(error[:, 0], error[:, 1]), 0)
    over = np.flatnonzero(residual > RESIDUAL_LIMIT * radius)
    # A bad match also inflates residuals of matches sharing its tiles, so only the worst one per tile goes.
    touched = set()
    for e in over[np.argsort(residual[over])[::-1]]:
        if not touched.intersection(edges[e]):
            active[e] = False
            touched.update(edges[e])
    return len(over) > 0


def solve(cols, rows, edges, candidates, radius):
    if cols < 3:
        raise ValueError("Need at least 3 columns to separate the row-start offset from the grid step")
    candidates = drop_camera_fixed(edges, candidates, radius)
    step_x = initial_step(edges, candidates, cols, True, radius)
    step_y = initial_step(edges, candidates, cols, False, radius)
    longest = max(np.linalg.norm(step_x), np.linalg.norm(step_y))
    if longest > MAX_STEP * radius:
        raise ValueError(f"Step of {longest:.0f} px leaves under 30% overlap in a {2 * radius} px lens; use a smaller pitch")
    check_plausible(step_x, step_y)
    design, sigmas, (row_at, column_0_at, column_at, slop_at) = layout(cols, rows)
    unknowns = np.zeros(design.shape[1])
    unknowns[:4] = [*step_x, *step_y]
    previous = None
    for attempt in range(20):
        measured = select_shifts(edges, candidates, (design @ unknowns).reshape(-1, 2), cols, radius, attempt == 0)
        active = np.isfinite(measured[:, 0])
        while active.any():
            unknowns = fit_unknowns(design, sigmas, edges, measured, active, radius)
            if not reject_outliers(edges, measured, active, (design @ unknowns).reshape(-1, 2), radius):
                break
        state = (active.tobytes(), np.where(active[:, None], measured, 0).tobytes())
        if state == previous:
            break
        previous = state
    horizontal = edges[:, 1] == edges[:, 0] + 1
    if (active & horizontal).sum() < 2 or not (active & ~horizontal).any():
        raise ValueError(f"Too few reliable matches to fit the grid; {HINT}")
    check_plausible(unknowns[0:2], unknowns[2:4])
    return Fit(
        step_x=unknowns[0:2], step_y=unknowns[2:4],
        column_0=unknowns[4:6] + unknowns[column_0_at:column_at].reshape(-1, 2),
        row_offsets=unknowns[row_at:column_0_at].reshape(-1, 2),
        column_offsets=unknowns[column_at:slop_at].reshape(-1, 2),
        slop=unknowns[slop_at:].reshape(-1, 2), positions=(design @ unknowns).reshape(-1, 2),
        shifts=measured, accepted=active,
    )
