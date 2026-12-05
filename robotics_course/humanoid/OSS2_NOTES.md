# OSS2 and the G1 course

The pinned SM64 checkout has 37 atlas JSON files. Together their definitions
contain 471 Stage nodes. The recurring structure is a coarse Stage key with
small local refinements for state that changes what can happen next. For
example, Rainbow Ride and Tick Tock Clock use timing and moving geometry,
the race atlases keep interaction progress, and the BLJ atlases separate
momentum and alignment before entering a trick. The full-route atlases layer
these decisions with filters on level, area, stars, keys, and other milestones.

## How the SM64 implementation searches

1. A worker samples an archive cell. The archive tracks visits and novelty
   separately for stages, milestone lanes, and cells. It restores a saved
   ancestor and replays inputs when the chosen node has no checkpoint of its own.
2. The registry generates directives for the restored state. It filters by
   existence, eligibility, and finite start ETA, then applies learned
   success rates and static atlas weights. Some steering directives can
   select a closer compatible cell. Momentum-chain directives preserve their
   current setup instead of using that shortcut.
3. A GA branches from the cell and plays short inputs. Each objective can
   seed steering, replace selected controller fields with a deterministic
   overlay, and supply its own horizon and ETA. Fitness rewards discounted
   ETA decreases. `Done` advances the objective. `Lost` ends the rollout.
4. The archive merges retained rollout states under their facet keys.
   An earlier arrival can replace the current cell for a compatible key.
   The search credits novelty and stage advancement, and can propagate a
   faster path by replaying an existing descendant's inputs.
5. The solved regime tightens an incumbent route. The distinct *visit
   portfolio* holds alternative verified trajectories with different timing,
   RNG, or arrival conditions, then selects which pieces can actually stitch.
   An apparently fast segment has limited value if its exit breaks the next
   segment. The full route still has to replay from reset.

The interfaces and implementation are in [Objective and ETA](../../sm64-AI-binds/objective-rrt-v2/core/src/lib.rs),
[directive selection](../../sm64-AI-binds/objective-rrt-v2/oss2/src/ga.rs),
[GA rollout and breeding](../../sm64-AI-binds/objective-rrt-v2/search/src/ga.rs),
[archive](../../sm64-AI-binds/objective-rrt-v2/oss2/src/archive.rs),
[worker scheduling and propagation](../../sm64-AI-binds/objective-rrt-v2/oss2/src/search.rs),
[atlas definitions](../../sm64-AI-binds/objective-rrt-v2/oss2/atlases),
[facet implementations](../../sm64-AI-binds/objective-rrt-v2/scattershot/src/objectives),
[directive implementations](../../sm64-AI-binds/objective-rrt-v2/objectives/src),
and [portfolio stitching](../../sm64-AI-binds/objective-rrt-v2/tools/gpu_matrix/dp_stitcher.py).

### What the pinned code actually runs

Reading the 37 checked-in core atlas JSON trees at `ea2d67d` gives 1,597
declared nodes across 66 kinds, including 471 stages, 152 Lens, 26 PhaseLens,
33 RngLens and three ClockHand instances. These counts precede runtime trick
attachment and exclude the separate scout atlases. PhaseLens partitions time
within a region. ClockHand reads the actual moving object's angular position.
On a compliant foothold the equivalent observation is the displaced ball and
the foot approaching it. The spring-ball facet now measures offsets to the
live cap for both feet in flight or double support. Across five historical
replays that split six previously shared buckets and left ball-region
reentries at zero. [Lens implementation](../../sm64-AI-binds/objective-rrt-v2/scattershot/src/objectives/lens.rs)
and [five-replay audit](../artifacts/data/ball_landing_facet_audit.json).

The Rust atlas executable defaults to a 95% GA frame allocation and winner
harvesting. It chooses an eligible objective for an expansion and optimizes
inputs for that objective. In steering jobs it can retarget to a compatible
archive cell, with exceptions for momentum-sensitive moves. The optional
policy inventory can run policies from the same starting state and seed the
GA with the controls they actually played. The pole redirect is especially
relevant to robotics. It remembers speed at contact, tests speed and heading
on exit, and marks precisely timed controller inputs for mutation.
[Atlas defaults](../../sm64-AI-binds/objective-rrt-v2/oss2/src/config.rs),
[policy seeds](../../sm64-AI-binds/objective-rrt-v2/policy/src/seed.rs)
and [pole redirect](../../sm64-AI-binds/objective-rrt-v2/objectives/src/extra/tech/poleredirect.rs).

The G1 hard-course Python search samples and mutates directive identity and
harvests every visited prefix. The first 4,096-candidate Gauntlet
experiment sampled a single generation from one parent, in 16 physical
shards. Its 121 values included four 29-joint residual knots across 500
control frames. All 4,096 fell before the third knot could contribute. In
that run, 2,193 reached ball one and none reached ball two. This measures
that command distribution, not the effect of breeding. The practice runner
can compare fresh parameters against mutation of retained archive parents,
with both arms replaying any selected prefix from reset.
[G1 hard search](../search.py), [Warp population](gpu_batch.py)
and [practice search](practice/run.py).

### What the stock walker can explain

On the full Gauntlet with active sweepers, ten straight controls tested
0.6, 1.0, 1.3, 1.6 and 1.9 m/s, each with immediate motion and with the
recording's initial settling time. Their maximum was one gate. Matching
only the recorded forward speed reached zero gates. Supplying the recorded
steering reached three. The full recorded controls reached four and fell
six frames after the fourth contact when continued at the final forward
speed. These deterministic controls share a reset and run in MuJoCo Warp
on its CPU backend. The comparison measures steering and overlay effects
on this tape. A fresh-goal versus bred-goal comparison is still needed
to measure the contribution of search. [Baseline runner](stock_baseline.py)
and [per-trial gate and fall frames](../artifacts/data/gauntlet_stock_baseline.json).

### Skills beyond waypoint tracking

The winding walkway is a steering control. Its authored markers supply the
centerline. The controller samples speed, look-ahead and steering parameters,
and physical contact credits each gate. It can finish without jumping.
Use the tilted tiles to isolate uphill placement, foot clearance and useful
exit momentum before returning to the sprung balls.

The next skill target is two consecutive airborne transfers.

| Phase | Atlas and facets | Directive and success evidence |
| --- | --- | --- |
| Load and launch | Source and destination collider IDs, takeoff edge, landing polygon, local normal, measured foot contacts, pelvis velocity projected across the gap, loaded knee angle and rate. | Start a bound from a supported state. Vary the load duration, stance knee/ankle extension, and arm swing. Judge takeoff by upward impulse integrated over stance and the velocity when support ends. |
| Land and rebound | Target-relative swing foot offset and velocity, which foot is leading, predicted time to the surface, space left to place the foot, and motion of the support. | Place the swing foot on the moving target. Record first contact, support normal and slip. Credit the full skill only after a second legal launch and landing, or a settled final landing. |
| Pass a moving sweeper | Swept volume, collision body, safe passage region. Activate angle, angular velocity and predicted clearance near the encounter. | Search entry time and brace or duck timing. Require physical passage and recovered balance on the exit support. |

The practice replay [transfer audit](practice/transfers.py) identifies
adjacent, unambiguous source-to-target contacts separated by controller
samples with no foot support. It reports the observed duration and the
length of target support. New practice replays also record which foot first
touched each target. Contact changes within a 20 ms tick still require
physics-substep measurements. No airborne credit
is inferred from a horizontal distance or from the usual course gate count.

The first practice limb directive is enabled with `--bank-step`. It observes
each ankle's world orientation and the actual support surface for each foot.
It rotates a loaded ankle toward the bank under that foot. For a free foot
it adjusts ankle roll toward the upcoming surface and coordinates hip, knee
and ankle flexion for clearance. With alternating 10° banks and 3 cm gaps,
the selected trial touched two ordered tiles before falling. The right foot
first touched tile one at frame 55 and tile two at frame 116. The sweep at
45° reached one tile. [Limb controller](practice/controller.py) and
[10° contact history](../artifacts/data/practice_bank_step_10.json).

The comparison should use the same routes, targets, resets and simulator
budget for the stock waypoint follower, fresh directive parameters and
archive-guided mutation. Use a single directive family per optimization
batch, and carry several approach states with different feet, velocities
and obstacle phases. Qualify a portfolio entry by replaying the complete
sequence from reset and testing the same entry on held-out spacing, lateral
offset or obstacle phase. Publish the trial denominator and the rejected
attempts alongside the best clip.

## Robotics implementation

- The [hard atlas](hard/atlas.json) orders physical contact gates. It defines
  the runway, force-limited sweeping poles, three movable sprung balls,
  landing, and two-stage steep finish ramp.
- The [facet keys](hard/facets.py) preserve stance, support surface, position,
  momentum, and heading. Pole angle and swing direction enter the key only
  near a pole. Ball deflection and entry momentum enter only near the
  current ball. This prevents a phase-incompatible arrival from erasing a
  usable setup without splitting the entire archive by obstacle phase.
- The [directive registry](hard/directives.py) generates bounded speed,
  timing, steering, and joint-offset candidates separately by stage. It tracks
  tried, met, and lost by family. [Limb overlays](directives.py) edit selected
  executed joint targets in stance-aware groups. The stock G1 policy still
  supplies the nominal target every frame. The simulator clips overlay
  amplitude, joint targets, and motor torques.
- The [shared search](../search.py) restores archived states, scores
  directive variants by discounted ETA improvement, and keeps first-or-faster
  prefixes. Full MuJoCo integration state and ONNX observation history are
  captured. [Balance-route branching](maneuvers.py) probes running overlays from
  archived single-support states and verifies any finishing result. The G1
  port does not perform the original engine's state-hash DP stitching.

## Simulator comparison

On one Antioch RTX PRO 6000 session, the single-environment MuJoCo G1 loop
completed 1,091 control frames in 1.29 wall seconds and passed four gates.
The Isaac Sim 6.0.1 PhysX loop imported the same 29-joint MJCF and ran the
same 50 Hz policy and 500 Hz torque updates. Its two transfers fell at
control frames 96 and 97 before the first gate, at about 17 control frames
per wall second. This comparison includes the Python and Kit stepping
overheads and uses one environment. It does not measure GPU-batched training
or isolate physics solver speed. The Isaac importer requires the engine's
MuJoCo 3.8.0 dependency even though search uses MuJoCo 4.1.0.

Use MuJoCo for the current branching search. The next fair Isaac comparison
requires a functioning PhysX locomotion controller, a validated snapshot
boundary, and a batched environment runner. [Isaac comparison program](isaac_compare.py)

### G1 posture and obstacle lenses

The [robot facets](facets.py) use body-frame velocity instead of conflating
forward movement with sideways drift. The walking key keeps contact mode,
coarse knee symmetry, fore-aft foot separation, heading, and gross trunk lean.
Flight keys instead keep vertical velocity, leg tuck, and angular rates.
Crouch keys keep pelvis height and hip, knee, and ankle angles. Prone, supine,
and side keys use gravity direction and torso, arm, and knee support groups.
These recovery keys describe starting states. They do not supply a get-up policy.

The beam lens uses lateral support error from the linear inverted-pendulum
capture-point estimate. This is a tread-width and balance heuristic, so it
is only emitted with a nearby supporting surface. Live pole angle and
direction distinguish waiting windows. The ball lens keeps support-leg
extension, free-foot reach, ball deflection, and approach vertical speed.
The incline and launch lenses emphasize knee and ankle range and vertical
momentum. Full controller history remains in savestates.
[Capture-point derivation](https://groups.csail.mit.edu/robotics-center/public_papers/Koolen19.pdf#page=34)

On the 340-frame hard-course replay, the coarsened posture key yielded 169
cells versus 172 with the prior key, while splitting 51 legacy cells that
contained more than one new state descriptor. Median dwell was one frame
with both keys. Standing, crouching, and flight were present in that replay.
The posture-aware exploration still ended before ball two.

### GPU sampling

[MuJoCo Warp batch sampler](gpu_batch.py) ran on an Antioch RTX PRO 6000 with
the same G1 model. It used CUDA PD and physics updates with batched CPU ONNX
inference. End-to-end rates were 388, 413, and 339 control frames per second
at 32, 128, and 512 worlds respectively. The top eight short approach
candidates from each batch stayed upright when replayed on CPU. Their CPU
positions differed from CUDA by centimetres. The batch did not run to the
first gate. Keep final acceptance on the CPU verifier and avoid treating
GPU candidates as exact CPU continuations.
[Benchmark data](../artifacts/data/gpu-batch.json)

### Wide GPU generations and trajectory refinement

The GPU GA used 128 worlds per generation for three generations on one
Antioch RTX PRO 6000. It carried over 16 elites, allocated 32 random
immigrants, and filled the remaining population by crossover and mutation.
Peak throughput was 419 control frames/s. The best GPU runway position moved
forward by about 15 mm from generation one to generation three. This probe
optimized a short approach segment. [GA measurements](../artifacts/data/gpu-ga.json)

The long-jump refinement uses gradual lowering, stance-leg extension, late
foot reach, and knee flexion to absorb landing. The winner improved
foot-contact span from 0.828 m to 0.874 m and reduced sampled RMS joint jerk
over the launch and landing window by 41%. The contact instrumentation
separates vertical ground impulse, launch feasibility, flight ETA, and
landing load. Completion still requires an upward release, a foot crossing
the entire gap, and an upright stop. [Athletics jump mechanics](https://worldathletics.org/disciplines/jumps/long-jump)

For running directives, stance impulse, swing recovery, and backwards foot
motion relative to the body at touchdown are separate search parameters.
Saved-state search can vary the stock target with phase-specific joint
masks. Changes use the simulated robot's joint and torque limits.
[Sprint force orientation](https://pubmed.ncbi.nlm.nih.gov/22422028/) ·
[Maximal-speed sprint mechanics](https://pubmed.ncbi.nlm.nih.gov/11053354/)

### Isolating the ball transfer

The hard-course runner supports a practice layout with the push poles
raised out of reach. The beam, sprung balls, gate geometry, and actuator
limits stay in place. Record the layout in each replay so a result from
practice cannot pass as a full-course run. Use `--park-poles --target-stage 4`
to isolate the second-ball transfer and `--verify PATH` to check a saved replay.

The optional `--transfer-rank` favors an upward foot contact, low yaw error,
and controlled vertical velocity on a ball. Those features help distinguish
an arrival that can push off again from a glancing touch near the edge.
The gate still requires an actual contact with the next ball.

The transfer search estimates the upward launch-speed deficit at the next
gate from current pelvis height, forward speed, and gravity. It also
scores predicted lateral error and uses that score to select successful
approaches for mutation. A ball-contact facet retains the surface-normal
height component and the contacted ball's vertical velocity, distinguishing
a rising support from a compressing one. These estimates guide search.
The gate still requires a physical foot contact.

From the best upward-moving first-ball checkpoint, a 64-branch grid tried
lead-foot targets on the displaced second ball. None reached the next gate.
In a representative attempt, the pelvis slowed from 2.22 to 0.97 m/s in
three control frames, while both feet remained behind it. The short upward
pulse at the first gate is an insufficient launch metric by itself. The
next approach search needs to preserve momentum after the final first-ball
contact and leave the lead leg in a position to swing forward.

The split takeoff extends a supported leg while bringing the free thigh
forward. Its rollout evaluates several frames beyond the gate, which
lets the archive keep intermediate states during the next transfer.
A bounded sweep on the full course generated a branch touching ball two
while the pelvis was short of the gate. Refining that branch cleared
the original ball-two gate with the sweepers active. Search now rewards
verified foot contact with the intended support before its gate.
[Verified ball-two replay](../artifacts/data/split_takeoff_refined.json)

The lateral takeoff adds hip-roll offsets based on projected lateral
drift. A targeted branch cleared the second gate three frames earlier,
then reached 2.61 m/s forward with the pelvis at y = 0.408 m. Lateral
velocity was still +1.42 m/s, away from ball three at y = -0.10 m.
A second sweep scored projected lateral error directly and found a
similar arrival. These results point to the approach onto ball two
as the place to change the lateral impulse.
[Earlier second-ball replay](../artifacts/data/lateral_takeoff_refined.json)

The hard-course archive now uses region-scoped obstacle lenses like the
SM64 PhaseLens. Nearby sweepers contribute wrapped drive phase, angle,
and angular speed. Each nearby sprung ball contributes deflection and
vertical velocity under its own identity, including in overlapping
regions. On the 432-frame second-ball replay this added 15 distinct
posture cells, with the same eight facet reentries.

The full-course 24-candidate population explored 2,736 rollouts with
the phase lenses and earlier branching enabled. It retained the
four-gate seed. Integrated simulation contact forces on that seed
showed +36.8 N·s sideways impulse from the first ball and +5.1 N·s
from the second. The ball facet now includes the signed lateral
component of the support normal to preserve contact-side alternatives.
[Measured ball impulses](../artifacts/data/ball_contact_impulses.json)

The center-plant directive targets the displaced ball with the free leg,
keeping the support leg on the stock policy. A 300-branch sweep cleared
ball one 258 times. The selected slower-drift first-ball checkpoint
had +0.460 m/s lateral and +1.149 m/s upward pelvis velocity, compared
with +0.510 and +1.205 m/s on the earlier upward-launch checkpoint.
The contact normal was almost identical, so the slower drift comes
from the approach and does not establish a change in contact side.
[Center-plant replay](../artifacts/data/center_first_ball.json)

`adaptive_bound` chooses between support-leg extension, spring loading,
and world-space swing-ankle placement. It redirects toward the next
obstacle once the foot is on the intended ball. The archive can also
sample `--diverse-handoffs` to allocate expansions across contact and
velocity bins near the last few gates. Evaluate controller changes with
no `--seed-replay`, so the run-up and all obstacle controls originate at
reset. Internal archive checkpoints still restore simulation state for
branching, as in OSS2.

### Queue searches from reset

The batch runner uses a single installed Python environment and refills
workers as soon as a trial exits. Every seed gets its own replay and log.
The summary records exit codes, confirmed gates, rollout counts, and
search duration as trials finish.

```bash
uv run --no-project --with-requirements robotics_course/humanoid/requirements.txt python -m robotics_course.humanoid.hard.batch --workers 3 --trials 12 --seconds 45 --target-stage 5 --output /tmp/alloy-oss2-batch
```

`--pink-noise .035` is an experimental alternative. A run-seeded 1/f
waveform perturbs the sagittal leg targets during ball directives.
A gene sets its signed amplitude, and the replay stores the final
perturbed inputs. Compare against `--pink-noise 0` on matched seeds
and budgets. The stock policy and actuator clipping still apply.

Combine `--pink-noise .055 --coupled-noise --noise-knots 4` for the
32-parameter ball genome. The six pitch-joint channels and one shared
stance/swing channel each have four interpolated gain knots over the
first 0.48 seconds. The noise genes have an independent random stream
from the four directive genes. Saved tapes retain the exact controls.

For CPU trials with a limited wall budget, `--approach-population 12
--population 64` preserves smaller generations through the beam and
first ball approach, then widens search in regions reached from a ball.
The clock is checked between rollouts, so a partial final generation
can still contribute verified archive states.

### Goal-conditioned skill candidates

`--sample-goals` evolves two ball-relative offsets for the approach
and swing-foot target. The authored geometry and gate checks stay fixed.
An initial 31-second reset-origin run cleared ball one. The six-seed
queue uses the same option and retains verified replays.

The [ProtoMotions G1 tracker model card](https://github.com/NVlabs/ProtoMotions/blob/ad3be4df7d0841c30d2cb1e26d2a60262ce43b6d/data/pretrained_models/motion_tracker/g1-bones-deploy/MODEL_CARD.md)
describes a candidate for a pretrained skill pool. The pinned 22.6 MB
ONNX loads with ONNX Runtime on CPU and its SHA-256 matches the LFS
object. It expects four future reference poses and velocities plus
current state and action history. It emits 29 joint targets and PD gains.
A skill adapter must supply the reference trajectory and map exactly to
the trained joint, quaternion, and control conventions. The load check
does not establish motion tracking or ball transfers.

Use `--random-only --sample-goals` to sample the current directive pool
without breeding. The archive still records visited states and selects
later expansion parents. Compare this option with the same total rollout
count and environment seeds before attributing gains to breeding.

For matched search comparisons, `--rollouts` caps total evaluations
regardless of generation count. Pair it with `--random-only` for direct
sampling or `--immigrant-fraction .25` to keep fresh goals alongside
mutated elites. The time limit can still end a run early, so use completed
rollout counts to check that allocation actually matched.

### Holosoma jump-reference probe

This opt-in CPU probe compares stock G1 walking with two temporary
Holosoma-FastSAC joint target blends on flat tiles with physical 3 cm
gaps. All three worlds reset before using the same sampled goals. The
archived smooth jump supplies reference poses from 16 frames before
takeoff through 30 frames after it. The new course runs use their own
contacts and stock policy state. Joint targets use the project's G1 PD
controller and retain the checkpoint's DOF order and scaling.

The [official model card](https://github.com/amazon-far/holosoma/blob/7f6bfc2876c1db8c4f280d9d4ea78c275b6fbb77/src/holosoma_tracker/MODEL_CARD.md)
lists Apache-2.0 for upstream code and leaves the checkpoint license
pending. It also identifies third-party training data terms. To run
the experiment, fetch the checkpoint directly from the
[official release](https://github.com/amazon-far/holosoma/releases/tag/holosoma-tracker-v1.0)
and pass a local path. The probe checks the pinned SHA-256 before loading.

```bash
curl --fail --location https://github.com/amazon-far/holosoma/releases/download/holosoma-tracker-v1.0/holosoma_local_fastsac.onnx \
  --output /tmp/holosoma_local_fastsac.onnx
uv run --no-project --with-requirements robotics_course/humanoid/requirements.txt \
  --with mujoco-warp==4.1.0 --with onnx \
  python -m robotics_course.humanoid.practice.holosoma_jump_probe \
  --checkpoint /tmp/holosoma_local_fastsac.onnx \
  --reference robotics_course/artifacts/data/smooth_jump.json \
  --output /tmp/holosoma_jump_probe.json
```

The bounded 5-second comparison left stock upright at gate 3. Both
tracker blends fell after gate 2. Simultaneous loss of foot support
did not occur in the 50 Hz samples around the seam. The 0.38 blend
reproduced both gates, the terminal fall, and the final pose and velocity
in an independent reset replay. [Diagnostic](../artifacts/data/holosoma_jump_probe.json)
