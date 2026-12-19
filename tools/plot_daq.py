"""Plot results/xcp_daq.csv (XCP DAQ capture) as a dependency-free SVG: results/xcp_daq.svg."""

from __future__ import annotations

import csv
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
W, H, PAD_L, PAD_R = 900, 420, 70, 20
PANELS = [  # (title, columns, colours, unit)
    (
        "Phase currents (XCP DAQ, 10 ms event)",
        ["phase_current_u_A", "phase_current_v_A", "phase_current_w_A"],
        ["#2f6fb3", "#d9822b", "#3a9a5b"],
        "A",
    ),
    ("Motor speed", ["motor_speed_rpm"], ["#7a4fb5"], "rpm"),
]


def main() -> None:
    rows = list(csv.DictReader((ROOT / "results" / "xcp_daq.csv").open()))
    t = [float(r["t_s"]) for r in rows]
    t_max = t[-1] or 1.0
    ph = (H - 60) / len(PANELS)
    out = [
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {W} {H}" width="{W}" height="{H}" '
        'font-family="sans-serif" font-size="12">',
        f'<rect width="{W}" height="{H}" fill="white"/>',
    ]
    for k, (title, cols, colours, unit) in enumerate(PANELS):
        y0 = 30 + k * ph
        h = ph - 40
        vals = [float(r[c]) for r in rows for c in cols]
        lo, hi = min(vals), max(vals)
        span = (hi - lo) or 1.0
        x = lambda tt: PAD_L + (W - PAD_L - PAD_R) * tt / t_max  # noqa: E731

        def y(v: float, y0: float = y0, h: float = h, lo: float = lo, span: float = span) -> float:
            return y0 + h - h * (v - lo) / span

        out.append(f'<text x="{PAD_L}" y="{y0 - 8:.0f}" font-weight="bold">{title}</text>')
        out.append(
            f'<rect x="{PAD_L}" y="{y0:.0f}" width="{W - PAD_L - PAD_R}" height="{h:.0f}" '
            'fill="none" stroke="#bbb"/>'
        )
        for v in (lo, (lo + hi) / 2, hi):
            out.append(f'<text x="{PAD_L - 6}" y="{y(v) + 4:.1f}" text-anchor="end">{v:.0f} {unit}</text>')
        for c, colour in zip(cols, colours, strict=True):
            pts = " ".join(f"{x(tt):.1f},{y(float(r[c])):.1f}" for tt, r in zip(t, rows, strict=True))
            out.append(f'<polyline fill="none" stroke="{colour}" stroke-width="1.2" points="{pts}"/>')
            out.append(
                f'<text x="{W - PAD_R - 5}" y="{y0 + 14 + 14 * cols.index(c):.0f}" text-anchor="end" '
                f'fill="{colour}">{c}</text>'
            )
    for s in range(int(t_max) + 1):
        xx = PAD_L + (W - PAD_L - PAD_R) * s / t_max
        out.append(f'<text x="{xx:.1f}" y="{H - 12}" text-anchor="middle">{s} s</text>')
    out.append(
        f'<text x="{W / 2}" y="{H - 0.5}" text-anchor="middle" fill="#666" font-size="10">'
        f"{len(rows)} DAQ samples from the simulated inverter</text>"
    )
    out.append("</svg>")
    (ROOT / "results" / "xcp_daq.svg").write_text("\n".join(out) + "\n")
    print(f"{len(rows)} samples plotted")


if __name__ == "__main__":
    main()
