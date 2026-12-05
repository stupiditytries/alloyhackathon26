"""Replay the measured precision strides from reset and check authored contacts."""

from robotics_course.humanoid.sim import DT
from map_trial import MapTrial
from stage_search import Controls, course_state, traverse, walk

def replay_precision(metadata, source, observe=None):
    robot=MapTrial(metadata)
    robot.overlay_limit=.62
    robot.begin()
    nodes={n["id"]:n for n in metadata["route_graph"]["nodes"]}
    routes={row["id"]:row for row in metadata["route_graph"]["routes"]}
    frames=0
    gates=[]
    actual_lanes=[]
    contact_windows={}
    for step in source["approach_stages"]:
        route=routes[step["route_id"]]
        supported=set()
        def record(frame, sim):
            supported.update(sim.grounds())
            if observe:
                observe(frame,sim,len(gates))
        frames,outcome=traverse(robot,route,nodes,Controls(**step["controls"]),frames,record)
        if outcome!="passed" or not supported.intersection(route["platforms"]):
            return {"finished":False,"gates":gates,"elapsed_s":frames*DT,
                    "outcome":outcome if outcome!="passed" else "off_route","actual_route_ids":actual_lanes}
        gates.append(route["to"])
        actual_lanes.append(route["id"])
    route=routes[source["route_ids"][-1]]
    y=route["entry"][1]
    frames,outcome=walk(robot,nodes[route["from"]]["center"][0],y,Controls(.55),frames=frames)
    if outcome!="passed":
        return {"finished":False,"gates":gates,"elapsed_s":frames*DT,
                "outcome":outcome,"actual_route_ids":actual_lanes}
    for control in source["commands"]:
        x,y_now,z,_,upright=course_state(robot)
        grounded=robot.grounds()
        for platform in route["platforms"]:
            if platform in grounded:
                span=contact_windows.setdefault(platform,[frames,frames])
                span[1]=frames
        if z<metadata["fall_below_z"] or upright<.7:
            return {"finished":False,"gates":gates,"elapsed_s":frames*DT,
                    "outcome":"fall","actual_route_ids":actual_lanes,"contact_windows":contact_windows}
        robot.advance(control)
        frames+=1
        if observe and frames%5==0:
            observe(frames,robot,len(gates))
    if list(contact_windows)!=route["platforms"]:
        return {"finished":False,"gates":gates,"elapsed_s":frames*DT,
                "outcome":"missing ordered precision contacts","actual_route_ids":actual_lanes,
                "contact_windows":contact_windows}
    actual_lanes.append(route["id"])
    def record_finish(frame,sim):
        if observe:
            observe(frame,sim,len(gates))
    frames,outcome=walk(robot,nodes["finish"]["center"][0],y,Controls(.55),gate="finish",
                        frames=frames,observe=record_finish)
    if outcome=="passed":
        gates.append("finish")
    return {"finished":outcome=="passed","gates":gates,"elapsed_s":frames*DT,
            "outcome":"finished" if outcome=="passed" else outcome,"actual_route_ids":actual_lanes,
            "contact_windows":contact_windows}
