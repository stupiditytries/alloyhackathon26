"""Generate a standalone course comparison from the team's version 1 run JSON."""
import argparse
import json
import math
from collections import defaultdict
from html import escape
from pathlib import Path
from statistics import median

ROUTES = {"beam": "Beam", "walkway": "Walkway", "offset": "Offset crossing"}
CONDITIONS = [(s, w) for s in ("dry", "wet") for w in ("calm", "gusty")]


def render(data):
    if not isinstance(data, dict) or data.get("version") != 1 or not isinstance(data.get("runs"), list):
        raise ValueError("Expected version 1 and a runs array")
    source = data.get("source")
    if not isinstance(source, str) or not source.strip():
        raise ValueError("Provide a source for this set of runs")
    groups = defaultdict(list)
    seen = set()
    for index, run in enumerate(data["runs"], 1):
        if not isinstance(run, dict):
            raise ValueError(f"Run {index} must be an object")
        identity = run.get("id")
        condition = (run.get("surface"), run.get("wind"))
        route = run.get("route")
        elapsed = run.get("time_s")
        if not isinstance(identity, str) or not identity.strip() or identity in seen:
            raise ValueError(f"Run {index} needs a unique text id")
        if route not in ROUTES or condition not in CONDITIONS or type(run.get("finished")) is not bool:
            raise ValueError(f"Invalid route, condition or finish flag for {identity}")
        if type(elapsed) not in (int, float) or not math.isfinite(elapsed) or elapsed < 0:
            raise ValueError(f"Invalid time_s for {identity}")
        seen.add(identity)
        groups[route, condition].append(run)

    panels = []
    for timed in (False, True):
        rows = []
        times = [median([r["time_s"] for r in group if r["finished"]])
                 for group in groups.values() if any(r["finished"] for r in group)]
        scale = max(times, default=0) if timed else 1
        for route, name in ROUTES.items():
            cells = []
            for condition in CONDITIONS:
                group = groups.get((route, condition), [])
                finishes = [r["time_s"] for r in group if r["finished"]]
                if not group or (timed and not finishes):
                    cells.append("<td class=missing>" + ("No runs" if not group else "No finishes") + "</td>")
                    continue
                value = median(finishes) if timed else len(finishes) / len(group)
                label = f"{value:.2f} s" if timed else f"{value:.0%} · {len(finishes)}/{len(group)}"
                width = 100 * value / scale if scale else 0
                cells.append(f'<td>{label}<div class="track"><i style="width:{width:.3f}%"></i></div></td>')
            rows.append(f'<tr><th scope="row">{name}</th>{"".join(cells)}</tr>')
        title = "Median finish time" if timed else "Finish rate"
        note = "Seconds across successful trials only. Shorter bars mean faster finishes." if timed else "Finishes divided by trials. Longer bars mean more frequent finishes."
        headers = "".join(f'<th scope="col">{s.title()} · {w}</th>' for s, w in CONDITIONS)
        panels.append(f'<section><h2>{title}</h2><p>{note}</p><div class="scroll"><table aria-label="{title}"><thead><tr><th>Route</th>{headers}</tr></thead><tbody>{"".join(rows)}</tbody></table></div></section>')
    return f"""<!doctype html><html lang="en"><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<title>Course trial results</title><style>
*{{box-sizing:border-box}}body{{margin:0;background:#f4f5ef;color:#172c2b;font:16px system-ui,sans-serif}}
main{{max-width:1060px;margin:auto;padding:clamp(16px,5vw,64px)}}h1{{font-size:clamp(32px,5vw,58px);margin:0;letter-spacing:-.05em}}
h2{{margin:0;font-size:25px}}p{{color:#465c59}}section{{background:white;border:1px solid #ccd5cc;border-radius:12px;padding:24px;margin:24px 0}}
.scroll{{overflow:auto}}table{{border-collapse:collapse;width:100%;min-width:560px;table-layout:fixed}}
th,td{{text-align:left;padding:12px 8px;border-bottom:1px solid #dfe5df;font-variant-numeric:tabular-nums}}
thead th,.missing{{color:#586964;font-size:14px}}.track{{height:8px;background:#e6ece7;margin-top:7px}}
i{{display:block;height:100%;background:#137768}}section+section i{{background:#996021}}
</style><main><h1>Course trial results</h1><p>{escape(source)} · {len(seen)} trials</p>{''.join(panels)}</main></html>"""


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("runs", type=Path)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    try:
        args.output.write_text(render(json.loads(args.runs.read_text(encoding="utf-8"))), encoding="utf-8")
    except (ValueError, OSError) as error:
        parser.exit(1, f"{error}\n")
