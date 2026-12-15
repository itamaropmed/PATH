"""Plot production convergence from runs/prod/summary.json: uncovered P3 shifts and weekly-hours violation over time.

    python3 tools/plot_convergence.py runs/prod/summary.json runs/prod/convergence.png
"""

import json
import sys

import matplotlib

matplotlib.use('Agg')
import matplotlib.pyplot as plt  # noqa: E402


def main() -> None:
    runs = [r for r in json.load(open(sys.argv[1])) if r['run'].startswith('t') and r['curve']]
    fig, (top, bottom) = plt.subplots(2, 1, figsize=(9, 7), sharex=True)
    for run in sorted(runs, key=lambda r: (-r['time_limit_s'], r['run'])):
        t = [p['t'] for p in run['curve']]
        style = '-' if 'nostop' in run['run'] else '--'
        top.step(t, [p['uncovered_p1_p2_p3'][2] for p in run['curve']], style, where='post', label=run['run'])
        bottom.step(t, [p['weekly_hours_violation'] for p in run['curve']], style, where='post', label=run['run'])
    top.set_ylabel('uncovered P3 shifts')
    bottom.set_ylabel('weekly-hours violation (h)')
    bottom.set_xlabel('solver seconds (after ~2 min model build)')
    top.set_xscale('symlog', linthresh=30)
    top.legend(fontsize=8, ncol=2)
    top.grid(alpha=0.3)
    bottom.grid(alpha=0.3)
    fig.suptitle('Production staff-rostering engine on Mayo CT, 24 weeks (16 threads, energy2)')
    fig.tight_layout()
    fig.savefig(sys.argv[2], dpi=150)


if __name__ == '__main__':
    main()
