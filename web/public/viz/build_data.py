"""Build compact browser data from the course owner's ghost export and route_eval fit."""
import argparse
import json
import math
import random
from collections import Counter
from pathlib import Path

parser = argparse.ArgumentParser()
parser.add_argument('ghosts', type=Path)
parser.add_argument('output', type=Path)
parser.add_argument('--revision', required=True)
args = parser.parse_args()
from route_eval.reliability import fit, crossing

data = json.loads(args.ghosts.read_text())
fork = [r for r in data['runs'] if r['section'] == 'fork']
balls = [r for r in data['runs'] if r['section'] == 'balls']
levels = sorted({r['friction'] for r in fork})
seeds = sorted({r['seed'] for r in fork})
routes = {}
for route in sorted({r['route'] for r in fork}):
    rows = [r for r in fork if r['route'] == route]
    by_key = {(r['friction'], r['seed']):r for r in rows}
    if len(by_key) != len(rows) or len(rows) != len(levels)*len(seeds):
        raise ValueError('Expected one paired observation per route, level and seed')
    def counts(draw):
        return {mu:(sum(by_key[mu,s]['outcome']=='finish' for s in draw),len(draw)) for mu in levels}
    observed = counts(seeds)
    rng = random.Random(173)
    samples = [counts(rng.choices(seeds,k=len(seeds))) for _ in range(1000)]
    crossings = sorted(crossing(fit(c),.90) for c in samples)
    upper = crossings[949]
    point = crossing(fit(observed),.90)
    # Suppress extrapolations or a target unsupported anywhere in observed data.
    supported = min(levels)<=point<=max(levels) and min(levels)<=upper<=max(levels) and max(k/n for k,n in observed.values())>=.90
    series=[]
    for mu in levels:
        k,n=observed[mu]
        rates=sorted(c[mu][0]/n for c in samples)
        series.append(dict(mu=mu,k=k,n=n,rate=k/n,lo=rates[24],hi=rates[974]))
    routes[route]=dict(series=series,screening_limit=upper if supported else None,
                       times=[[r['friction'],r['time_s'],r['seed']] for r in rows if r['outcome']=='finish'],
                       falls=[[r['friction'],*r['fall_xyz'][:2]] for r in rows if r['fall_xyz'] is not None],
                       paths=[r['path'][::3] for r in rows if r['friction']==max(levels) and r['outcome']=='finish'][:1])
ball_counts={}
for r in balls:
    level=ball_counts.setdefault(r['friction'],Counter())
    category='landed' if r['outcome']=='landed' else ' + '.join(sorted(r['last_support'])) or 'unknown'
    level[category]+=1
# Keep the presentation example fixed across course revisions and show cohort counts separately.
example = {}
for r in fork:
    if r['friction'] == .35 and r['seed'] == 102:
        dt = data['path_every_frames'] / data['control_hz']
        example[r['route']] = dict(outcome=r['outcome'], time_s=r['time_s'],
            samples=[[round(min((i+1)*dt, r['time_s']), 4), *xyz[:2]] for i,xyz in enumerate(r['path'])])
if set(example) != {'fast','safe'}:
    raise ValueError('Missing matched example for seed 102 at friction 0.35')
out=dict(example=dict(mu=.35, seed=102, routes=example),course=data['course_id'],revision=args.revision,routes=routes,levels=levels,
         seed_count=len(seeds),fork_runs=len(fork),ball_runs=len(balls),ball_counts=ball_counts)
args.output.write_text(json.dumps(out,allow_nan=False,separators=(',',':'))+'\n')
