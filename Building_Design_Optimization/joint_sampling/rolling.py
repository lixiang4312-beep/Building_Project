"""Initial Sobol sample, rolling LHS validation, rolling surrogate search (the best design under the PPD limit)
and rolling front search (the whole Pareto front and its knee) for the joint study.

Every batch is a folder: plan.csv holds the designs (and the predictions made before EnergyPlus ran),
results.csv the EnergyPlus results. Running a function again reads the folders that are complete and
simulates only what is missing, so raising max_rounds continues from the last saved round.

The model is one GP per target (bdopt GPSurrogate) on two targets:
    Score [kWh]   = lighting + heating / 4.6 + cooling / 5.4   (oat_results.electricity)
    PPD>20% [%]   = share of the occupied person-hours with PPD > 20 %, thermostat on   (comfort.py)
"""
from pathlib import Path

import numpy as np
import pandas as pd
from bdopt import Problem
from bdopt.adaptive.criteria import propose_acquisition
from bdopt.optimize import ParetoFront, nsga2
from bdopt.sampling import lhs, sobol
from bdopt.surrogate import GPSurrogate

from oat_results import electricity, save_results

SCORE = "Score [kWh]"
PPD = "PPD>20% [%]"
TARGETS = [SCORE, PPD]
PPD_LIMIT = 20.0                     # a design is feasible when PPD>20% [%] <= PPD_LIMIT

# Rolling LHS: a round passes when every value is <= its limit; it stops after `passes` passes in a row.
LHS_LIMITS = pd.Series({
    "Score NMAE [%]": 2.0,
    "Score max error [%]": 5.0,          # % of the mean EnergyPlus score of the batch
    "PPD MAE [pp]": 1.0,
    "PPD max error [pp]": 3.0,
    "PPD missed violations": 0,          # predicted feasible, infeasible in EnergyPlus
})
LHS_PASSES = 2                       # default of `passes` (01)

# Rolling search: it stops when the best feasible EnergyPlus score improved by less than SEARCH_IMPROVEMENT %
# over the last SEARCH_WINDOW rounds and the last `passes` rounds in a row passed these checks on their 12 best
# predicted designs (default 1: only the last round, as in 01).
SEARCH_LIMITS = pd.Series({
    "Score NMAE best [%]": 1.0,
    "Predicted best error [%]": 1.0,     # the design predicted best: |predicted - EnergyPlus| / EnergyPlus
})
SEARCH_MIN_FEASIBLE = 80.0           # % of the 12 best predicted designs feasible in EnergyPlus
SEARCH_IMPROVEMENT, SEARCH_WINDOW = 0.5, 3

# Rolling front search: a round passes when the EnergyPlus results of its front designs (knee, both ends, spread)
# are all within these errors of the predictions, the knee (closest to the ideal point over the whole front) moved
# less than this from the previous round, and no explore design came out below the predicted front; it stops after
# `passes` passes in a row.
FRONT_LIMITS = pd.Series({
    "Front max score error [%]": 1.0,    # |predicted - EnergyPlus| / EnergyPlus, worst front design of the round
    "Front max PPD error [pp]": 1.0,
    "Knee score change [%]": 0.5,        # predicted knee against the predicted knee of the previous round
    "Knee PPD change [pp]": 1.0,         # the front is flat at the knee: NSGA-II alone moves it ~0.7 points in PPD
    "Explore designs below the front": 0,
})
# An explore design is below the front when it is feasible in EnergyPlus and no design of the predicted front is
# within this of it or better (electricity in %, PPD in points): it beats the front by more than the front's error.
BELOW_FRONT_MARGIN = pd.Series({SCORE: 1.0, PPD: 1.0})


# -- batches ------------------------------------------------------------------------------------------
def read_csv(path):
    return pd.read_csv(path, index_col="design_id", float_precision="round_trip")


def batch(folder, make_plan, evaluator):
    """The plan of a folder (made once by make_plan, then read) and its EnergyPlus results."""
    folder = Path(folder)
    if not (folder / "plan.csv").is_file():
        folder.mkdir(parents=True, exist_ok=True)
        make_plan().to_csv(folder / "plan.csv")
    plan = read_csv(folder / "plan.csv")
    if not (folder / "results.csv").is_file():
        names = evaluator.problem.parameter_names
        res = evaluator.evaluate(plan[names].reset_index(drop=True), keep_input=True)
        res.insert(0, "design_id", plan.index)
        save_results(res, folder / "results.csv")                 # energy in kWh
    results = read_csv(folder / "results.csv")
    results[SCORE] = electricity(results)
    return plan, results


def saved(folder, name="results.csv"):
    """A saved file of a batch folder, or of every round_XX of a folder, in order (nothing is simulated)."""
    folder = Path(folder)
    paths = [folder / name] if (folder / name).is_file() else sorted(folder.glob(f"round_*/{name}"))
    data = pd.concat([read_csv(p) for p in paths])
    if name == "results.csv":
        data[SCORE] = electricity(data)
    return data


def initial(problem, evaluator, folder, n=128, seed=0):
    """n Sobol designs and their EnergyPlus results: the first training data."""
    def make_plan():
        plan = sobol(problem, n, seed=seed)
        plan.index = pd.Index([f"SOBOL{i:03d}" for i in range(1, n + 1)], name="design_id")
        return plan
    return batch(folder, make_plan, evaluator)[1]


# -- surrogate ----------------------------------------------------------------------------------------
def fit(problem, data):
    """GP on the score and the PPD share of data."""
    return GPSurrogate(n_restarts=2).fit_unit(problem.encode(data), data[TARGETS].to_numpy(float))


def predict(problem, model, designs):
    """Predicted score and PPD share, and the standard deviation of the predicted score."""
    U = problem.encode(designs)
    out = pd.DataFrame(model.predict_unit(U), index=designs.index, columns=[f"Predicted {t}" for t in TARGETS])
    out[f"Predicted std {SCORE}"] = model.predict_unit_std(U)[:, 0]
    return out


# -- rolling LHS --------------------------------------------------------------------------------------
def lhs_checks(plan, results, ppd_limit=PPD_LIMIT):
    error = plan[[f"Predicted {t}" for t in TARGETS]].set_axis(TARGETS, axis=1) - results[TARGETS]
    mean = results[SCORE].mean()
    missed = (plan[f"Predicted {PPD}"] <= ppd_limit) & (results[PPD] > ppd_limit)
    return pd.Series({
        "Score NMAE [%]": 100 * error[SCORE].abs().mean() / mean,
        "Score max error [%]": 100 * error[SCORE].abs().max() / mean,
        "PPD MAE [pp]": error[PPD].abs().mean(),
        "PPD max error [pp]": error[PPD].abs().max(),
        "PPD missed violations": int(missed.sum()),
    })


def rolling_lhs(problem, evaluator, train, folder, max_rounds=8, batch_size=16, seed=0, ppd_limit=PPD_LIMIT,
                passes=LHS_PASSES):
    """Each round: predict a fresh LHS batch, simulate it, score the predictions, add it to the training data.

    Returns the training data with every simulated round, and one row of checks per round.
    """
    rows, streak = [], 0
    for r in range(1, max_rounds + 1):
        def make_plan():
            plan = lhs(problem, batch_size, seed=seed + r)
            plan.index = pd.Index([f"LHS{r:02d}_{i:02d}" for i in range(1, batch_size + 1)], name="design_id")
            return plan.join(predict(problem, fit(problem, train), plan))

        plan, results = batch(Path(folder) / f"round_{r:02d}", make_plan, evaluator)
        checks = lhs_checks(plan, results, ppd_limit)
        passed = bool((checks <= LHS_LIMITS).all())
        streak = streak + 1 if passed else 0
        rows.append({"Round": r, "Training designs": len(train), **checks, "Pass": passed})
        train = pd.concat([train, results])
        print(f"LHS round {r}: {'pass' if passed else 'fail'}, {streak}/{passes} passes in a row", flush=True)
        if streak >= passes:
            break
    history = pd.DataFrame(rows).set_index("Round")
    history.to_csv(Path(folder) / "history.csv")
    return train, history


# -- rolling search -----------------------------------------------------------------------------------
class _Archive:
    """The surrogate as the optimizer's objective: the predicted score plus a penalty above the PPD limit.
    Every design the optimizer tries is kept: the batch is chosen among them."""

    def __init__(self, model, ppd_limit):
        self.model, self.ppd_limit, self.points = model, ppd_limit, []

    def evaluate_unit(self, U):
        self.points.append(np.array(U, dtype=float))
        y = self.model.predict_unit(U)
        return y[:, :1] + 1e3 * np.maximum(0.0, y[:, 1:] - self.ppd_limit)


def search_plan(problem, train, r, seed=0, ppd_limit=PPD_LIMIT, n_best=12, n_explore=4, spacing=0.03,
                pop_size=64, n_gen=64):
    """n_best designs with the lowest predicted score and n_explore with the largest predicted uncertainty,
    all predicted feasible and at least `spacing` apart (unit cube, largest coordinate difference) from each
    other and from the training data."""
    model = fit(problem, train)
    archive = _Archive(model, ppd_limit)
    nsga2(Problem(problem.parameters, [SCORE]), archive, pop_size=pop_size, n_gen=n_gen, seed=seed + r)

    pool = problem.decode(np.unique(np.vstack(archive.points).round(9), axis=0))
    pool = pool.join(predict(problem, model, pool))
    pool = pool[pool[f"Predicted {PPD}"] <= ppd_limit].reset_index(drop=True)
    U, taken = problem.encode(pool), problem.encode(train)
    chosen, kinds = [], []
    for kind, order, n in [
        ("best", np.argsort(pool[f"Predicted {SCORE}"].to_numpy()), n_best),
        ("explore", np.argsort(-pool[f"Predicted std {SCORE}"].to_numpy()), n_explore),
    ]:
        added = 0
        for i in order:
            if added == n:
                break
            if np.abs(np.vstack([taken, U[chosen]]) - U[i]).max(axis=1).min() >= spacing:
                chosen.append(i)
                kinds.append(kind)
                added += 1
    if len(chosen) < n_best + n_explore:
        print(f"Round {r}: only {len(chosen)} designs found at spacing {spacing}.")
    plan = pool.iloc[chosen].assign(selection=kinds)
    plan.index = pd.Index([f"SEARCH{r:02d}_{i:02d}" for i in range(1, len(plan) + 1)], name="design_id")
    return plan


def best_feasible(data, ppd_limit=PPD_LIMIT):
    return data.loc[data[PPD] <= ppd_limit, SCORE].min()


def rolling_search(problem, evaluator, train, folder, max_rounds=32, seed=0, ppd_limit=PPD_LIMIT, passes=1,
                   **choice):
    """Each round: fit, search the surrogate (NSGA-II), simulate 12 best + 4 uncertain designs, add them.

    choice: n_best, n_explore, spacing, pop_size, n_gen (see search_plan).
    Returns the training data with every simulated round, and one row of checks per round.
    """
    rows, incumbents, streak = [], [best_feasible(train, ppd_limit)], 0
    for r in range(1, max_rounds + 1):
        plan, results = batch(Path(folder) / f"round_{r:02d}",
                              lambda: search_plan(problem, train, r, seed, ppd_limit, **choice), evaluator)
        train = pd.concat([train, results])
        incumbents.append(best_feasible(train, ppd_limit))

        best = plan["selection"].eq("best")
        predicted, actual = plan.loc[best, f"Predicted {SCORE}"], results.loc[plan.index[best], SCORE]
        top = predicted.idxmin()
        checks = pd.Series({
            "Score NMAE best [%]": 100 * (predicted - actual).abs().mean() / actual.mean(),
            "Predicted best error [%]": 100 * abs(predicted[top] - actual[top]) / actual[top],
        })
        feasible = 100 * (results.loc[plan.index[best], PPD] <= ppd_limit).mean()
        improvement = (100 * (incumbents[-1 - SEARCH_WINDOW] - incumbents[-1]) / incumbents[-1 - SEARCH_WINDOW]
                       if len(incumbents) > SEARCH_WINDOW else np.nan)
        passed = bool((checks <= SEARCH_LIMITS).all()) and feasible >= SEARCH_MIN_FEASIBLE
        streak = streak + 1 if passed else 0
        converged = streak >= passes and improvement < SEARCH_IMPROVEMENT
        rows.append({"Round": r, "Training designs": len(train) - len(results), **checks,
                     "Feasible best [%]": feasible, "Best feasible score [kWh]": incumbents[-1],
                     f"Improvement over {SEARCH_WINDOW} rounds [%]": improvement,
                     "Pass": passed, "Converged": converged})
        print(f"Search round {r}: best feasible {incumbents[-1]:.1f} kWh, "
              f"{'pass' if passed else 'fail'} ({streak}/{passes} in a row){', converged' if converged else ''}", flush=True)
        if converged:
            break
    history = pd.DataFrame(rows).set_index("Round")
    history.to_csv(Path(folder) / "history.csv")
    return train, history


# -- rolling front search -----------------------------------------------------------------------------
def _spread(F, n):
    """n rows of F (sorted along the front) evenly spaced in length along the scaled front."""
    S = (F - F.min(axis=0)) / np.where(np.ptp(F, axis=0) > 0, np.ptp(F, axis=0), 1.0)
    s = np.r_[0.0, np.cumsum(np.hypot(*np.diff(S, axis=0).T))]
    return sorted({int(np.abs(s - v).argmin()) for v in np.linspace(0, s[-1], n)})


def front_plan(problem, train, r, seed=0, ppd_limit=PPD_LIMIT, n_front=12, n_explore=6, spacing=0.03,
               pop_size=100, n_gen=150, kappa=2.0):
    """The designs of round r, and the predicted front they come from.

    knee     the knee of the predicted front (closest to the ideal point over the whole front)
    end      both ends of the front: the lowest PPD and the lowest electricity (they scale the knee search)
    front    n_front designs evenly spread along the front up to the PPD limit
    explore  n_explore designs off the front, by the platform's lower confidence bound (bdopt propose_acquisition
             'lcb': predicted minus kappa standard deviations of a randomly weighted sum of the two targets, a new
             weight for each design): where the surrogate, at its most optimistic, says a design could beat the
             front. Kept only if its optimistic PPD is within the limit.
    The knee and the ends are always taken; the others at least `spacing` apart (unit cube, largest coordinate
    difference) from each other and from the training data."""
    targets = Problem(problem.parameters, TARGETS)
    model = fit(problem, train)
    front = nsga2(targets, model, pop_size=pop_size, n_gen=n_gen, seed=seed)    # same seed every round: the knee
                                                                                 # moves only with the surrogate
    knee = front.closest_to_ideal()
    full = front.df.sort_values(PPD).reset_index(drop=True)
    U, taken = problem.encode(full), problem.encode(train)

    def far(u, picked):
        return np.abs(np.vstack([taken, *picked]) - u).max(axis=1).min() >= spacing

    rows = {int(np.abs(problem.encode(knee.to_frame().T) - U).max(axis=1).argmin()): "knee"}
    for i in [0, int(full[SCORE].to_numpy().argmin())]:                  # lowest PPD, lowest electricity
        rows.setdefault(i, "end")
    n_feasible = int((full[PPD] <= ppd_limit).sum())                     # sorted by PPD: the first rows
    added = 0
    for i in _spread(full[TARGETS].to_numpy(float)[:n_feasible], 3 * n_front):
        if added < n_front and i not in rows and far(U[i], [U[list(rows)]]):
            rows[i] = "front"
            added += 1
    plan = full.loc[list(rows), problem.parameter_names].assign(selection=list(rows.values()))

    rng, picked = np.random.default_rng(seed + r), [U[list(rows)]]
    X, Y = taken, train[TARGETS].to_numpy(float)
    explore = []
    for _ in range(20 * n_explore):
        if len(explore) == n_explore:
            break
        u = propose_acquisition("lcb", X, Y, model, 1, rng, problem=targets, avoid=np.vstack(picked))
        if model.predict_unit(u)[0, 1] - kappa * model.predict_unit_std(u)[0, 1] <= ppd_limit and far(u[0], picked):
            explore.append(u[0])
            picked.append(u)
    if len(plan) + len(explore) < 3 + n_front + n_explore:
        print(f"Round {r}: only {len(plan) - 3} front and {len(explore)} explore designs found.")
    if explore:
        plan = pd.concat([plan, problem.decode(np.array(explore)).assign(selection="explore")], ignore_index=True)
    plan.index = pd.Index([f"FRONT{r:02d}_{i:02d}" for i in range(1, len(plan) + 1)], name="design_id")
    return plan.join(predict(problem, model, plan)), full


def below_front(results, front, ppd_limit=PPD_LIMIT, margin=BELOW_FRONT_MARGIN):
    """True for each design of results that is feasible and that no design of the front comes within margin of."""
    F = front[TARGETS].to_numpy(float)
    near = [((F[:, 0] <= s * (1 + margin[SCORE] / 100)) & (F[:, 1] <= p + margin[PPD])).any()
            for s, p in results[TARGETS].to_numpy(float)]
    return (results[PPD] <= ppd_limit) & ~pd.Series(near, index=results.index)


def rolling_front(problem, evaluator, train, folder, max_rounds=32, seed=0, ppd_limit=PPD_LIMIT, passes=3,
                  **choice):
    """Each round: fit, find the front on the surrogate (NSGA-II), simulate its knee, its ends, designs spread along
    it and designs off it that could beat it (front_plan), add them. Each round folder also keeps the predicted front
    (front.csv), against which its explore designs are checked.

    choice: n_front, n_explore, spacing, pop_size, n_gen, kappa (see front_plan).
    Returns the training data with every simulated round, and one row of checks per round.
    """
    rows, streak, previous = [], 0, None
    for r in range(1, max_rounds + 1):
        here = Path(folder) / f"round_{r:02d}"

        def make_plan():
            plan, front = front_plan(problem, train, r, seed, ppd_limit, **choice)
            front[problem.parameter_names + TARGETS].to_csv(here / "front.csv", index=False)
            return plan
        plan, results = batch(here, make_plan, evaluator)
        train = pd.concat([train, results])
        below = below_front(results[plan["selection"].eq("explore")], pd.read_csv(here / "front.csv"), ppd_limit)

        error = plan[[f"Predicted {t}" for t in TARGETS]].set_axis(TARGETS, axis=1) - results[TARGETS]
        error[SCORE] = 100 * error[SCORE].abs() / results[SCORE]
        error[PPD] = error[PPD].abs()
        on_front, explore = plan["selection"].ne("explore"), plan["selection"].eq("explore")
        knee = plan.loc[plan["selection"].eq("knee"), [f"Predicted {t}" for t in TARGETS]].iloc[0]
        moved = (pd.Series({"Knee score change [%]": 100 * abs(knee.iloc[0] / previous.iloc[0] - 1),
                            "Knee PPD change [pp]": abs(knee.iloc[1] - previous.iloc[1])})
                 if previous is not None else pd.Series({"Knee score change [%]": np.nan, "Knee PPD change [pp]": np.nan}))
        previous = knee
        checks = pd.concat([pd.Series({"Front max score error [%]": error.loc[on_front, SCORE].max(),
                                       "Front max PPD error [pp]": error.loc[on_front, PPD].max()}), moved,
                            pd.Series({"Explore designs below the front": int(below.sum())})])
        passed = bool((checks <= FRONT_LIMITS).all())                   # a NaN (round 1: no knee before) fails
        streak = streak + 1 if passed else 0
        rows.append({"Round": r, "Training designs": len(train) - len(results), **checks,
                     "Explore mean score error [%]": error.loc[explore, SCORE].mean(),
                     "Explore mean PPD error [pp]": error.loc[explore, PPD].mean(),
                     f"Knee predicted {SCORE}": knee.iloc[0], f"Knee predicted {PPD}": knee.iloc[1],
                     f"Knee EnergyPlus {SCORE}": results.loc[knee.name, SCORE],
                     f"Knee EnergyPlus {PPD}": results.loc[knee.name, PPD], "Pass": passed})
        print(f"Front round {r}: knee {results.loc[knee.name, SCORE]:.1f} kWh, PPD {results.loc[knee.name, PPD]:.1f} %, "
              f"{int(below.sum())} explore below the front, {'pass' if passed else 'fail'} ({streak}/{passes} in a row)",
              flush=True)
        if streak >= passes:
            break
    history = pd.DataFrame(rows).set_index("Round")
    history.to_csv(Path(folder) / "history.csv")
    return train, history
