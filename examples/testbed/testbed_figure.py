"""The testbed: one figure that holds every kind of thing panelist lays out, with made-up data. Test
changes on it.

It is an ordinary plotting script (it knows nothing about panelist); `build()` is also the editor
adapter named in panelist-layouts/. Each panel is there for what it makes panelist handle:

a  lines: two labelled, one unlabelled (series key #2), an error band and error bars (palette recolouring), its
   own legend inside the plot (Legend target: columns, frame, title, corner), a note in plot coordinates
b  scatter on a log x axis with a colorbar of its own (a target, b.cbar), an arrow annotation
c  grouped bars in desaturated, seaborn-like colours with error bars; values in percent (tick format), a legend
   outside the plot on the right (carried by its Axes)
d  a heatmap (image: fixed aspect, y downward) with the bars under it that share its x axis (one plot of two Axes)
e  twin y axes (twinx: one frame) with values in the thousands, its lines in a figure legend
f  a main plot with an inset plot inside its frame (inset connector; the inset goes with its host)
g  a 3D surface (z ticks)
h  symlog and logit axes side by side sharing y (crop and readout through their transforms)
i  a subfigure with its own title, two plots and one colorbar shared by the row (i.cbar; stays at the panel level)
Figure texts: a suptitle, a supylabel, a footnote (fig.text, no target), panel letters (Text targets).
The script uses constrained layout, so layout_engine "keep" has an engine to keep.
"""

import matplotlib.pyplot as plt
import numpy as np

LETTER_PT = 9


def build():
    rng = np.random.default_rng(7)
    fig = plt.figure(figsize=(7.2, 10.2), layout="constrained")
    gs = fig.add_gridspec(5, 2, height_ratios=[1, 1, 1.15, 1, 1.05])
    t = {}

    # a: lines, band, error bars, own legend, a note in plot coordinates
    a = fig.add_subplot(gs[0, 0])
    x = np.linspace(0, 10, 120)
    for k, name in enumerate(["slow", "fast"]):
        y = np.exp(-x / (2 + 3 * k)) + rng.normal(0, 0.02, x.size)
        a.plot(x, y, label=name)
        a.fill_between(x, y - 0.05, y + 0.05, alpha=0.2)
    a.plot(x, 0.3 + 0.02 * np.sin(x), color="0.4", lw=0.8)  # unlabelled: series key "#2"
    a.errorbar(x[::20], np.exp(-x[::20] / 2), yerr=0.05, fmt="none", ecolor="C0", capsize=2)
    a.set(title="Signal decay", xlabel="Time (s)", ylabel="Amplitude")
    t["a.legend"] = a.legend(title="Rate", frameon=True, loc="upper right")
    t["a.note"] = a.text(0.03, 0.06, "n = 120", transform=a.transAxes, fontsize=7)
    t["a"] = a

    # b: scatter on a log axis with its own colorbar, an arrow annotation
    b = fig.add_subplot(gs[0, 1])
    xs = 10 ** rng.uniform(0, 3, 150)
    sc = b.scatter(
        xs,
        np.log10(xs) + rng.normal(0, 0.3, xs.size),
        c=rng.uniform(0, 1, xs.size),
        s=8,
        cmap="viridis",
    )
    b.set_xscale("log")
    b.set(title="Dose response", xlabel="Dose (µg)", ylabel="Effect")
    b.annotate(
        "plateau", xy=(500, 2.7), xytext=(20, 3.4), arrowprops={"arrowstyle": "->"}, fontsize=7
    )
    t["b.cbar"] = fig.colorbar(sc, ax=b, label="Weight").ax  # a target, so it moves with its plot
    t["b"] = b

    # c: grouped bars, desaturated colours, error bars, percent values, a legend outside on the
    # right
    c = fig.add_subplot(gs[1, 0])
    groups, w = np.arange(4), 0.38
    for k, (name, col) in enumerate([("control", "#5b7fa6"), ("treated", "#c27b4e")]):
        v = rng.uniform(20, 80, 4)
        c.bar(
            groups + (k - 0.5) * w,
            v,
            w,
            yerr=rng.uniform(2, 6, 4),
            color=col,
            label=name,
            capsize=2,
        )
    c.set(
        title="Accuracy",
        ylabel="Correct (%)",
        xticks=groups,
        xticklabels=["A", "B", "C", "D"],
        ylim=(0, 100),
    )
    t["c.legend"] = c.legend(loc="center left", bbox_to_anchor=(1.0, 0.5), frameon=False)
    t["c"] = c

    # d: a heatmap with the bars under it sharing its x axis (one plot of two Axes)
    sub = gs[1, 1].subgridspec(2, 1, height_ratios=[3, 1], hspace=0.05)
    d = fig.add_subplot(sub[0])
    m = np.corrcoef(rng.normal(size=(10, 40)))
    d.imshow(m, cmap="RdBu_r", vmin=-1, vmax=1, aspect="auto")
    d.set(title="Similarity", yticks=[])
    d.tick_params(labelbottom=False)
    d2 = fig.add_subplot(sub[1], sharex=d)
    d2.bar(np.arange(10), m.mean(axis=0), color="0.5")
    d2.set(ylabel="Mean")
    t["d"], t["d.bars"] = d, d2

    # e: twin y axes with thousands; its lines in a figure legend
    e = fig.add_subplot(gs[2, 0])
    yr = np.arange(2000, 2025)
    (l1,) = e.plot(yr, 12000 + 900 * np.cumsum(rng.normal(0.5, 1, yr.size)), label="cases")
    e.set(title="Cases and cost", xlabel="Year", ylabel="Cases")
    e2 = e.twinx()
    (l2,) = e2.plot(
        yr, 1e6 + 4e4 * np.cumsum(rng.normal(0.3, 1, yr.size)), color="C3", label="cost"
    )
    e2.set(ylabel="Cost (€)")
    t["e.figlegend"] = fig.legend(
        handles=[l1, l2], loc="outside lower center", ncols=2, frameon=False
    )
    t["e"], t["e.twin"] = e, e2

    # f: a main plot with an inset inside its frame
    f = fig.add_subplot(gs[2, 1])
    xf = np.linspace(0, 20, 400)
    f.plot(xf, np.sin(xf) * np.exp(-xf / 8), color="C2")
    f.set(title="Damped wave", xlabel="Time (s)", ylabel="Signal")
    fi = f.inset_axes([0.58, 0.58, 0.38, 0.36])
    fi.plot(xf, np.sin(xf) * np.exp(-xf / 8), color="C2")
    fi.set(xlim=(2, 5), ylim=(-0.8, 1.0))
    fi.tick_params(labelsize=6)
    t["f"], t["f.inset"] = f, fi

    # g: a 3D surface
    g = fig.add_subplot(gs[3, 0], projection="3d")
    gx, gy = np.meshgrid(np.linspace(-2, 2, 30), np.linspace(-2, 2, 30))
    g.plot_surface(gx, gy, np.exp(-(gx**2 + gy**2)), cmap="magma", linewidth=0)
    g.set(title="Surface", xlabel="x", ylabel="y", zlabel="z")
    t["g"] = g

    # h: symlog and logit axes side by side, sharing y
    hs = gs[3, 1].subgridspec(1, 2, wspace=0.08)
    h1 = fig.add_subplot(hs[0])
    xh = np.linspace(-500, 2000, 300)
    h1.plot(xh, np.tanh(xh / 300), color="C4")
    h1.set_xscale("symlog", linthresh=10)
    h1.set(title="Symlog", ylabel="Response")
    h2 = fig.add_subplot(hs[1], sharey=h1)
    p = np.linspace(0.01, 0.99, 200)
    h2.plot(p, np.tanh((p - 0.5) * 4), color="C5")
    h2.set_xscale("logit")
    h2.set(title="Logit")
    h2.tick_params(labelleft=False)
    t["h.symlog"], t["h.logit"] = h1, h2

    # i: a subfigure with its own title, two plots and one colorbar for the row
    sf = fig.add_subfigure(gs[4, :])
    sf.suptitle("Maps", fontsize=9)
    i1, i2 = sf.subplots(1, 2)
    im = i1.imshow(rng.random((12, 12)), cmap="cividis")
    i2.imshow(rng.random((12, 12)), cmap="cividis")
    i1.set(title="Session 1", xticks=[], yticks=[])
    i2.set(title="Session 2", xticks=[], yticks=[])
    t["i.cbar"] = sf.colorbar(im, ax=[i1, i2], label="Level", shrink=0.8).ax
    t["i.left"], t["i.right"] = i1, i2

    # figure texts: suptitle and supylabel (no targets), a footnote (no target), panel letters
    # (targets)
    fig.suptitle("Testbed: every kind of plot panelist lays out", fontsize=11)
    fig.supylabel("Made-up data", fontsize=8)
    fig.text(0.01, 0.003, "Footnote: all values are simulated.", fontsize=6)
    fig.draw_without_rendering()  # constrained layout places the plots; the letters go above them
    corners = {"a": a, "b": b, "c": c, "d": d, "e": e, "f": f, "g": g, "h": h1}
    for letter, ax in corners.items():
        bb = ax.get_position()
        t[f"letter_{letter}"] = fig.text(
            bb.x0 - 0.05, bb.y1 + 0.01, letter, fontsize=LETTER_PT, fontweight="bold"
        )
    return fig, t


if __name__ == "__main__":
    fig, _ = build()
    plt.show()
