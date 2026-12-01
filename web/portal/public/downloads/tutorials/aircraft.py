"""Tiny single-runway model. Integer minutes and integer penalty units."""

from pathopt import Model, PluginSpec


def run(seconds=1):
    earliest = [0, 2, 4]
    target = [3, 5, 8]
    latest = [8, 10, 13]
    early_cost = [1, 2, 1]
    late_cost = [3, 2, 4]
    separation = [[0, 2, 3], [2, 0, 2], [3, 2, 0]]
    model = Model("single_runway")
    t = [model.int_var(earliest[i], latest[i], name=f"landing_{i}") for i in range(3)]
    # b_ij=1 means i lands before j. M makes the unused inequality redundant.
    big_m = max(latest) - min(earliest) + max(map(max, separation))
    for i in range(3):
        for j in range(i + 1, 3):
            before = model.bool_var(name=f"before_{i}_{j}")
            model.constraint(t[j] >= t[i] + separation[i][j] - big_m * (1 - before))
            model.constraint(t[i] >= t[j] + separation[j][i] - big_m * before)
    early = [model.max([target[i] - t[i], 0]) for i in range(3)]
    late = [model.max([t[i] - target[i], 0]) for i in range(3)]
    model.minimize(sum(early_cost[i] * early[i] + late_cost[i] * late[i] for i in range(3)))
    for i in range(3):
        model.path_block(f"aircraft_{i}", [t[i]])
    result = model.solve(
        seconds=seconds,
        workers=1,
        seed=0,
        alpha=64,
        generators=[PluginSpec(name="cpsat_lns")],
        selection="cpsat",
    )
    if result.errors or not result.values:
        raise RuntimeError(result.errors or "No feasible landing plan")
    times = [result.value(v) for v in t]
    assert all(a <= v <= b for a, v, b in zip(earliest, times, latest))
    order = sorted(range(3), key=lambda i: (times[i], i))
    assert all(times[j] >= times[i] + separation[i][j] for k, i in enumerate(order) for j in order[k + 1 :])
    cost = sum(
        early_cost[i] * max(0, target[i] - times[i]) + late_cost[i] * max(0, times[i] - target[i])
        for i in range(3)
    )
    assert abs(cost - result.objective) < 1e-9
    print("Landing times:", times, "penalty:", cost, "proof:", result.raw.proof_scope)
    return result


if __name__ == "__main__":
    run()
