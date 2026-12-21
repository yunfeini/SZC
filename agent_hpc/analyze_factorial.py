"""Seed-paired factorial contrasts. Positive effects favor D / complementarity."""
from pathlib import Path

import numpy as np
import pandas as pd
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt

HERE = Path(__file__).resolve().parent
METRICS = ["p95_s", "mean_s", "slo", "slot_h", "worst_s", "unused",
           "mean_width", "p95_t0", "p95_t1", "p95_t2"]
POLICIES = ["A16", "B", "C16", "D", "cap"]


def summarize(data):
    rng = np.random.default_rng(1206)
    effects, tuned = [], []
    for (name, load), group in data.groupby(["scenario", "load"]):
        assert group.groupby("seed").trace.nunique().eq(1).all()
        samples = rng.integers(0, 20, size=(10000, 20))
        for metric in METRICS:
            x = group.pivot(index="seed", columns="policy", values=metric)
            assert len(x) == 20 and not x.isna().any().any()
            a, b, c, d, cap = (x[p].to_numpy() for p in POLICIES)
            comparisons = {"D_vs_A": a-d, "D_vs_B": b-d, "D_vs_C": c-d,
                           "D_vs_cap": cap-d, "width_blind": a-b,
                           "visible_fixed": a-c, "interaction": (c-d)-(a-b)}
            if metric == "p95_s":
                comparisons["log_interaction"] = np.log((b*c)/(a*d))
                if name == "mixed":
                    for width in (1, 2, 4, 8, 24, 32, 48):
                        comparisons[f"interaction_w{width}"] = (
                            x[f"C{width}"].to_numpy()-d-x[f"A{width}"].to_numpy()+b)
            for key, v in comparisons.items():
                if metric == "slo":
                    v = -100*v
                low, high = np.quantile(v[samples].mean(axis=1), [.025, .975])
                effects.append(dict(scenario=name, load=load, metric=metric, contrast=key,
                                    effect=v.mean(), low=low, high=high, wins=int((v>0).sum())))
        if name == "mixed":
            x = group.pivot(index="seed", columns="policy", values="p95_s")
            for family in ("A", "C"):
                y = x.filter(regex=f"^{family}[0-9]+$")
                for seed in y.index:
                    pick = y.drop(seed).mean().idxmin()
                    tuned.append(dict(load=load, seed=seed, family=family, selected=pick,
                                      p95_s=y.loc[seed, pick], D=x.loc[seed, "D"]))
    return pd.DataFrame(effects), pd.DataFrame(tuned)


def plot(agg, effects):
    fig, axes = plt.subplots(1, 3, figsize=(12, 4.1), layout="constrained")
    mix = agg[agg.scenario == "mixed"]
    eff = effects[(effects.scenario == "mixed") & (effects.metric == "p95_s")]
    for ax, (metric, title) in zip(axes[:2], [("p95_s", "Session P95 (min)"),
                                             ("slot_h", "Reserved slot-hours / session")]):
        values = mix.pivot(index="load", columns="policy", values=metric)
        pos = np.arange(len(values))
        for i, (p, color, label) in enumerate(zip(POLICIES, ["#8896aa", "#3979b8", "#dea345",
                "#00836e", "#9e76ae"], ["A fixed", "B adaptive", "C cap + fixed", "D joint", "Cap only + adaptive"])):
            if metric == "p95_s":
                minutes = values[p].to_numpy()/60
                xp = pos+(i-2)*.15
                ax.scatter(xp, np.minimum(minutes,24), color=color, s=42, label=label)
                for idx in np.flatnonzero(minutes > 24):
                    ax.annotate(f"↑ {minutes[idx]:.1f}", (xp[idx],24), xytext=(0,8),
                                textcoords="offset points", ha="center", fontsize=8)
                ax.set_ylim(21,24.6)
            else:
                ax.bar(pos+(i-2)*.165, values[p], width=.155, color=color, label=label)
        ax.set_xticks(pos, [f"{v:.2f}" for v in values.index])
        ax.set_title(title, fontsize=11)
        ax.set_xlabel("Offered load (reference)")
    ax = axes[2]
    for i, (key, color, label) in enumerate([("D_vs_B", "#3979b8", "D vs B"),
                                             ("D_vs_C", "#c17e14", "D vs C"),
                                             ("D_vs_cap", "#9e76ae", "D vs cap")]):
        r = eff[eff.contrast == key].sort_values("load")
        ax.errorbar(np.arange(3)+(i-1)*.16, r.effect,
                    yerr=np.array([r.effect-r.low,r.high-r.effect]),
                    fmt="o", color=color, capsize=4, label=label)
    ax.axhline(0, color="#424a55", lw=.9)
    ax.set_xticks(range(3), [f"{v:.2f}" for v in r.load])
    ax.set_xlabel("Offered load (reference)")
    ax.set_title("P95 gain for D (s), paired 95% CI", fontsize=11)
    ax.legend(frameon=False, fontsize=8)
    for ax in axes:
        ax.spines[["top","right"]].set_visible(False)
        ax.grid(axis="y", alpha=.2)
        ax.set_axisbelow(True)
    fig.legend(*axes[0].get_legend_handles_labels(), loc="outside lower center",
               ncols=5, frameon=False, fontsize=9)
    fig.savefig(HERE/"factorial.png", dpi=170)


if __name__ == "__main__":
    data = pd.read_csv(HERE/"factorial_runs.csv")
    agg = data.groupby(["scenario", "load", "policy"])[METRICS].mean().reset_index()
    effects, tuned = summarize(data)
    for frame, name in [(agg, "means"), (effects, "effects"), (tuned, "heldout")]:
        frame.to_csv(HERE/f"factorial_{name}.csv", index=False, float_format="%.8f")
    print(agg[(agg.scenario == "mixed") & agg.policy.isin(POLICIES)].round(3).to_string(index=False))
    print(effects[(effects.scenario == "mixed") & (effects.metric == "p95_s")].round(3).to_string(index=False))
    print(tuned.groupby(["load","family"])[["p95_s","D"]].mean())
    plot(agg, effects)
