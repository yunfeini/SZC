"""Second factorial, precheck scope x selector. Dynamic only, B=2, fixed cooldown."""

import csv
import sys
from pathlib import Path
from statistics import fmean, median

from run import KEY


def compute(root):
    def table(name):
        with (root / name).open() as f:
            rows = list(csv.DictReader(f))
        data = {}
        for x in rows:
            if (
                x["condition"] != "dynamic"
                or x["cap"] != "2"
                or x["policy"] not in ("always", "direct")
            ):
                continue
            key = tuple(x[k] for k in KEY.split(","))
            assert key not in data
            data[key] = x
        assert len(data) == 1248 and (name == "runs.csv" or len(rows) == len(data))
        return data

    joint = table("runs.csv")
    seq = table("sequential.csv")
    assert joint.keys() == seq.keys()
    result = []
    for s in ("pai", "hpc"):
        for h in ("0", "20"):
            keys = [k for k in joint if k[0] == s and k[4] == h and k[-1] == "direct"]
            for mode in ("direct", "always", "interaction"):
                terms = {
                    "direct": [("direct", 1)],
                    "always": [("always", 1)],
                    "interaction": [("always", 1), ("direct", -1)],
                }[mode]

                def vals(m, group, keys=keys, terms=terms):
                    return [
                        sum(
                            sign * float(group[k[:-1] + (arm,)][m])
                            for arm, sign in terms
                        )
                        for k in keys
                    ]

                def delta(m, vals=vals):
                    return [
                        a - b for a, b in zip(vals(m, joint), vals(m, seq), strict=True)
                    ]

                y = delta("served")
                assert (
                    len(y) == 156
                    and not any(delta("submitted"))
                    and not any(vals("complement", seq))
                )
                result.append(
                    dict(
                        source=s,
                        reserve=h,
                        mode=mode,
                        n=len(y),
                        **{
                            f"{name}_{m}": round(fmean(vals(m, g)), 7)
                            for name, g in [("joint", joint), ("step", seq)]
                            for m in (
                                "served",
                                "competitive",
                                "complement",
                                "failed",
                                "paid",
                            )
                        },
                        **{
                            m: round(fmean(delta(m)), 7)
                            for m in ("served", "paid", "failed", "exhausted")
                        },
                        win=sum(v > 0 for v in y),
                        tie=y.count(0),
                        loss=sum(v < 0 for v in y),
                        minimum=min(y),
                        median=median(y),
                        maximum=max(y),
                    )
                )
    with (root / "pressure.csv").open("w") as f:
        w = csv.DictWriter(f, fieldnames=list(result[0]), lineterminator="\n")
        w.writeheader()
        w.writerows(result)


if __name__ == "__main__":
    compute(Path(sys.argv[1]))
