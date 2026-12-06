"""Estimate route reliability from valid, independent simulated trials."""
import math
import random
from statistics import median

if __package__:
    from .sweep import mock_trial, wilson
else:
    from sweep import mock_trial, wilson


def fit(counts):
    """Penalized logistic Newton fit in scaled coordinates, x=(mu-.7)/.1."""
    rows = [(10*(mu-.7), k, n) for mu,(k,n) in counts.items()]
    successes = sum(k for _,k,_ in rows)
    if len(rows)<2 or successes in (0,sum(n for _,_,n in rows)):
        return None
    a = b = 0.0
    for _ in range(100):
        ga, gb = -a/100, -b/100
        aa, ab, bb = .01, 0.0, .01
        for x,k,n in rows:
            p = 1/(1+math.exp(-max(-40,min(40,a+b*x))))
            residual = k-n*p
            weight = n*p*(1-p)
            ga += residual
            gb += residual*x
            aa += weight
            ab += weight*x
            bb += weight*x*x
        det = aa*bb-ab*ab
        da, db = (bb*ga-ab*gb)/det, (aa*gb-ab*ga)/det
        scale = max(1, abs(da)/2, abs(db)/2)
        a += da/scale
        b += db/scale
        if max(abs(da),abs(db)) < 1e-7:
            return a-7*b, 10*b
    return None


def tally(rows):
    counts = {}
    for mu,success in rows:
        k,n = counts.get(mu,(0,0))
        counts[mu] = k+success,n+1
    return counts


def crossing(params,target):
    if params is None or params[1]<=0:
        return math.inf
    return (math.log(target/(1-target))-params[0])/params[1]


def estimate(rows,target,reps,rng):
    counts = tally(rows)
    params = fit(counts)
    levels = sorted(counts)
    intervals = [wilson(*counts[m]) for m in levels]
    reversal = any(left[0]>right[1] for i,left in enumerate(intervals) for right in intervals[i+1:])
    result = dict(n_runs=len(rows),target_reliability=target,confidence=.95,
                  curve_params=dict(a=params[0],b=params[1]) if params else None,
                  reliable_friction_limit=None,crossing_interval=None,status="insufficient_evidence",
                  tested=[dict(friction=m,finishes=counts[m][0],trials=counts[m][1],interval95=wilson(*counts[m])) for m in levels])
    passing = [mu for mu,(k,n) in counts.items() if k == n]
    failing = [mu for mu,(k,n) in counts.items() if k == 0]
    if len(passing) == len(levels):
        result['status'] = 'passed_all_tested_levels'
    if len(failing) == len(levels):
        result['status'] = 'failed_all_tested_levels'
    if passing and failing and len(passing)+len(failing)==len(levels) and max(failing)<min(passing):
        mu = min(passing)
        n = counts[mu][1]
        lower = .05 ** (1/n)
        result.update(status='separated', lowest_all_pass_friction=mu,
                      highest_all_fail_friction=max(failing), all_pass_trials=n,
                      pointwise_success_lower_95=lower)
        if lower >= target:
            result['reliable_friction_limit'] = mu
        return result
    if reversal or (params and params[1]<0):
        result['status']='monotonicity_warning'
        return result
    point = crossing(params,target)
    if not any(0 < k < n for k,n in counts.values()) or not levels[0]<=point<=levels[-1]:
        return result
    samples = sorted(crossing(fit(tally(rng.choices(rows,k=len(rows)))),target) for _ in range(reps))
    low,high = [samples[math.ceil(q*reps)-1] for q in (.05,.95)]
    if math.isfinite(high):
        result['crossing_interval']=[low,high]
        if levels[0]<=high<=levels[-1]:
            result.update(status='estimated',reliable_friction_limit=high)
    return result


def collect(route,today,target,budget,runs,runner=mock_trial):
    rows=[]
    def batch(mu,n):
        for _ in range(n):
            seed=len(rows)
            ok,elapsed=runner('mock-course',route,mu,seed)
            if type(ok) is not bool or not math.isfinite(elapsed) or elapsed<0:
                raise ValueError("Invalid runner result")
            rows.append((mu,ok))
            runs.append(dict(id=f'{route}/{seed}',map_id='mock-course',route=route,seed=seed,
                             friction=mu,finished=ok,time_s=elapsed,fail_point=None,
                             surface='dry' if mu>=.8 else 'wet',wind='calm'))
    for mu in sorted({.4,today,1.}):
        batch(mu,10)
    while len(rows)<budget:
        interim=estimate(rows,target,80,random.Random(1900+len(rows)))
        bounds=interim['crossing_interval']
        if interim['status']=='monotonicity_warning' or (interim['status']=='estimated' and bounds[1]-bounds[0]<=.04):
            break
        point=crossing(fit(tally(rows)),target)
        counts=tally(rows)
        failures=[mu for mu,(k,n) in counts.items() if k==0]
        passes=[mu for mu,(k,n) in counts.items() if k==n]
        if all(k in (0,n) for k,n in counts.values()) and failures and passes and max(failures)<min(passes):
            next_mu=round((max(failures)+min(passes))/2,3)
        elif math.isfinite(point):
            offset=.025 if (len(rows)//5)%2 else -.025
            next_mu=max(.4,min(1.,round(point+offset,2)))
        else:
            counts=tally(rows)
            next_mu=min((i/100 for i in range(40,101,5)),key=lambda x:(counts.get(x,(0,0))[1],abs(x-.7)))
        batch(next_mu,min(5,budget-len(rows)))
    result=estimate(rows,target,1000,random.Random(723))
    result['route']=route
    # Only levels with at least ten observations can support the empirical rule.
    limit=None
    for entry in reversed(result['tested']):
        if entry['finishes']/entry['trials']<.9:
            break
        if entry['trials']>=10:
            limit=entry['friction']
    result['min_passing_friction']=limit
    times=[r['time_s'] for r in runs if r['route']==route and r['friction']==today and r['finished']]
    result['median_finish_s_today']=median(times) if times else None
    return result


def statistical_sweep(today,target,margin,budget):
    if not .4<=today<=1 or not 0<target<1 or not math.isfinite(margin) or margin<0 or budget<30:
        raise ValueError("Expected friction .4–1, target in (0,1), nonnegative margin and budget >=30")
    runs=[]
    routes=[collect(route,today,target,budget,runs) for route in ('beam','walkway')]
    supported=[r for r in routes if r['reliable_friction_limit'] is not None]
    for r in supported:
        r['shortfall']=max(0,r['reliable_friction_limit']+margin-today)
    eligible=[r for r in supported if r['shortfall']==0 and r['median_finish_s_today'] is not None]
    pick=min(eligible,key=lambda r:r['median_finish_s_today'],default=None)
    closest=min(supported,key=lambda r:r['shortfall'],default=None) if not pick else None
    return dict(version=1,source='Synthetic mock runner; statistical review',runs=runs,
                route_eval=dict(method='logistic_bootstrap',today=today,friction_margin=margin,
                                selected_route=pick['route'] if pick else None,
                                closest_route=closest['route'] if closest else None,
                                friction_shortfall=closest['shortfall'] if closest else None,routes=routes))
