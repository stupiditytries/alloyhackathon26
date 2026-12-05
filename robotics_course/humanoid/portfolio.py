"""Export reset-verified directive examples and exact checkpoint boundaries."""
import json

from ..artifact_paths import DATA
from .course import Course, STAGES as BALANCE_STAGES
from .hard.course import Gauntlet, STAGES as GAUNTLET_STAGES
from .hard.run import snapshot_hash as gauntlet_hash, verify as verify_gauntlet
from .jump import JumpCourse, replay as verify_jump
from .run import digest, verify


def validated_examples(filename, sim, verifier, hasher, segments):
    payload=json.loads((DATA/filename).read_text())
    sim.reset()
    frames={0:{"state_sha256":hasher(sim.snapshot()),"x_m":float(sim.read().xyz[0]),
              "stance":sim.read().stance}}
    boundaries={frame for _,start,end in segments for frame in (start,end)}
    def observe(frame,state):
        if frame in boundaries:
            frames[frame]={"state_sha256":hasher(sim.snapshot()),"x_m":float(state.xyz[0]),
                           "stance":state.stance}
    marks,checksum=verifier(sim,payload["commands"],observe)
    if checksum!=payload["final_state_sha256"] or marks!=payload["milestones"]:
        raise ValueError(f"Cannot register unverified replay {filename}")
    return [{"name":name,"replay":filename,"from_frame":start,"through_frame":end,
             "entry":frames[start],"exit":frames[end],"status":"verified"}
            for name,start,end in segments]


def stage_segments(marks, stages):
    return [(stage["id"],begin,end)
            for begin,end,stage in zip([0,*marks],marks,stages)]


def main():
    balance=json.loads((DATA/"balance.json").read_text())
    running=json.loads((DATA/"running_balance.json").read_text())
    gauntlet=json.loads((DATA/"gauntlet_runup.json").read_text())
    jump=json.loads((DATA/"smooth_jump.json").read_text())
    def jump_verify(sim,commands,observe):
        verdict,marks,digest=verify_jump(sim,commands,observe)
        if not verdict["completed"]:
            raise ValueError("jump example did not settle")
        return marks,digest

    entries = [
        *validated_examples("balance.json",Course(),verify,digest,
                            stage_segments(balance["milestones"],BALANCE_STAGES)),
        *validated_examples("running_balance.json",Course(long_approach=True),verify,digest,
                            [("runup_push_off",running["overlay"]["start"],
                              running["overlay"]["start"]+running["overlay"]["duration"])]),
        *validated_examples("smooth_jump.json",JumpCourse(jump["kicker_rise"],jump["mat_height"]),
                            jump_verify,digest,
                            [("jump_load_and_drive",jump["takeoff"][0]-8,jump["takeoff"][0]),
                             ("flight_reach",jump["takeoff"][0],jump["landing"][0]),
                             ("landing_and_stop",jump["landing"][0],len(jump["commands"]))]),
        *validated_examples("gauntlet_runup.json",Gauntlet(runup=True),verify_gauntlet,gauntlet_hash,
                            stage_segments(gauntlet["milestones"],GAUNTLET_STAGES)),
    ]
    report={"schema_version":1,"commands_between_checkpoints":"from_frame is the starting state; "
            "through_frame includes the final control","examples":entries,
            "open_directives":[{"name":"ball_to_ball_transfer","gates_reached":3,"target_gate":4}]}
    (DATA/"directive-portfolio.json").write_text(json.dumps(report,indent=2)+"\n")
    print(f"Verified and indexed {len(entries)} example segments")


if __name__=="__main__":
    main()
