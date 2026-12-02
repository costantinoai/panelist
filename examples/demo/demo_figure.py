"""A small four-panel demo figure with made-up data, used by the README screenshots.

It is an ordinary plotting script: it knows nothing about panelist. `build()` is also the editor
adapter named in panelist-layouts/demo.layout.json (an adapter returns the figure and its named
targets).
"""

import matplotlib.pyplot as plt
import numpy as np


def build():
    rng = np.random.default_rng(0)
    fig = plt.figure(figsize=(7, 4.3))
    a, b, c, d = (fig.add_subplot(2, 2, i) for i in range(1, 5))

    t = np.linspace(0, 10, 200)
    for k, name in enumerate(["slow", "fast"]):
        a.plot(t, np.exp(-t / (2 + 4 * k)) + rng.normal(0, 0.02, t.size), label=name)
    a.set(title="Signal decay", xlabel="Time (s)", ylabel="Amplitude")
    leg = a.legend(frameon=False)

    x = rng.normal(size=150)
    b.scatter(x, 0.6 * x + rng.normal(0, 0.6, x.size), s=8)
    b.set(title="Paired measures", xlabel="Measure 1", ylabel="Measure 2")

    m = np.corrcoef(rng.normal(size=(8, 40)))
    c.imshow(m, cmap="RdBu_r", vmin=-1, vmax=1)
    c.set(title="Similarity", xticks=[], yticks=[])

    d.hist(rng.gamma(2, 1, 500), bins=30)
    d.set(title="Response times", xlabel="Time (s)", ylabel="Count")

    fig.tight_layout()
    return fig, {"a": a, "b": b, "c": c, "d": d, "a.legend": leg}


if __name__ == "__main__":
    fig, _ = build()
    plt.show()
