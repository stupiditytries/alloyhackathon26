"use strict";
const el = id => document.getElementById(id);
const ctx = el("scene").getContext("2d");
const colors = ["#4697ec", "#43d0bf", "#fa985c", "#7cd995"];
let replay, frame = 0, playing = false, origin = 0, animation = 0;
const project = ([x, y, z]) => [140 + 210*x + 75*y, 412 - 32*x + 68*y - 165*z];

function shape(points, fill, stroke, width = 1) {
  ctx.beginPath();
  points.forEach((point, index) => index ? ctx.lineTo(...point) : ctx.moveTo(...point));
  if (fill) {
    ctx.closePath();
    ctx.fillStyle = fill;
    ctx.fill();
  }
  if (stroke) {
    ctx.strokeStyle = stroke;
    ctx.lineWidth = width;
    ctx.stroke();
  }
}

function dot(point, radius, color) {
  ctx.beginPath();
  ctx.arc(...point, radius, 0, 2*Math.PI);
  ctx.fillStyle = color;
  ctx.fill();
}

function label(text, point) {
  ctx.fillStyle = "#e7f2fb";
  ctx.font = "14px system-ui";
  ctx.textAlign = "center";
  ctx.fillText(text, ...point);
}

function draw() {
  if (!replay) return;
  ctx.fillStyle = "#081827";
  ctx.fillRect(0, 0, 960, 510);
  for (let x = -.5; x < 4.3; x += .25) {
    shape([project([x,-1.6,0]), project([x,1.6,0])], null, "#193246");
  }
  for (let y = -1.6; y < 1.7; y += .25) {
    shape([project([-.5,y,0]), project([4.2,y,0])], null, "#193246");
  }
  const pads = [replay.atlas.start, ...replay.atlas.stages];
  pads.forEach((pad, i) => {
    const [x,y] = pad.center, [w,d] = pad.size.map(v => v/2);
    const corners = [[x-w,y-d], [x+w,y-d], [x+w,y+d], [x-w,y+d]];
    const top = corners.map(p => project([...p,pad.top]));
    const bottom = corners.map(p => project([...p,0]));
    shape([top[1],top[2],bottom[2],bottom[1]], "#294a62");
    shape([top[2],top[3],bottom[3],bottom[2]], "#203a52");
    shape(top, colors[i % colors.length], "#e7f2fb");
    label(i ? pad.id.replaceAll("_", " ") : "start", project([x,y+.35,0]));
  });
  if (el("cells").checked) {
    for (const cell of replay.archive) {
      if (el("filter").value !== "all" && cell.stage !== Number(el("filter").value)) continue;
      ctx.globalAlpha = .25;
      dot(project(cell.xyz), cell.visits ? 3 : 1.6, colors[cell.stage % colors.length]);
    }
    ctx.globalAlpha = 1;
  }
  const state = replay.frames[frame];
  shape(replay.frames.slice(Math.max(0,frame-50), frame+1).map(s => project(s.xyz)), null, "#ffd475", 3);
  const [x,y,z] = state.xyz;
  const head = project([x,y,z+.27]);
  shape([project(state.xyz), head], null, "#d2e8ee", 11);
  dot(head, 11, "#edfaff");
  dot(project(state.xyz), 12, "#ffd475");
  el("scrub").value = frame;
  el("time").textContent = `${((frame+1)*replay.dt).toFixed(2)} s · Frame ${frame+1} / ${replay.frames.length}`;
  const format = values => values.map(v => Number(v).toFixed(2)).join(", ");
  el("telemetry").textContent = `Position (m)\n${format(state.xyz)}\nVelocity (m/s)\n${format(state.velocity)}\nForce (N)\n${format(state.control)}\nSupport: ${state.support < 0 ? "airborne" : pads[state.support].id ?? "start"}`;
  [...el("stages").children].forEach((li, i) => {
    li.firstChild.classList.toggle("active", i === Math.min(state.stage, pads.length-2));
  });
}

function stop() {
  playing = false;
  cancelAnimationFrame(animation);
  el("play").textContent = "Play";
}

function seek(index) {
  if (!replay) return;
  stop();
  frame = Math.max(0, Math.min(index, replay.frames.length-1));
  draw();
}

function tick(now) {
  if (!playing) return;
  const rate = Number(el("speed").value) / (replay.dt*1000);
  frame = Math.min(replay.frames.length-1, Math.floor((now-origin)*rate));
  draw();
  if (frame === replay.frames.length-1) stop();
  else animation = requestAnimationFrame(tick);
}

function toggle() {
  if (!replay) return;
  if (playing) return stop();
  if (frame === replay.frames.length-1) frame = 0;
  origin = performance.now() - frame*replay.dt*1000/Number(el("speed").value);
  playing = true;
  el("play").textContent = "Pause";
  animation = requestAnimationFrame(tick);
}

function load(data) {
  if (!data.frames?.length || !data.atlas?.stages?.length || !data.archive || !data.milestones) {
    throw Error("Choose a replay JSON exported by the robotics OSS2 runner.");
  }
  replay = data;
  el("error").hidden = true;
  el("play").disabled = false;
  el("scrub").max = data.frames.length-1;
  const duration = (data.frames.length*data.dt).toFixed(2);
  el("summary").textContent = `${duration} s verified runtime · ${data.baseline_frames-data.frames.length} frames faster than baseline`;
  el("archiveStats").textContent = `${data.archive.length.toLocaleString()} cells · ${data.stats.attempts.toLocaleString()} rollouts`;
  el("stages").replaceChildren();
  el("filter").replaceChildren(new Option("All stages", "all"));
  data.atlas.stages.forEach((stage, i) => {
    const item = document.createElement("li");
    const button = document.createElement("button");
    button.type = "button";
    button.textContent = stage.objective;
    button.addEventListener("click", () => seek(data.milestones[i]-1));
    item.append(button);
    el("stages").append(item);
    el("filter").add(new Option(stage.id.replaceAll("_", " "), i));
  });
  el("filter").add(new Option("Finished", data.atlas.stages.length));
  seek(0);
}

function report(error) {
  el("error").textContent = error.message;
  el("error").hidden = false;
}

el("play").addEventListener("click", toggle);
el("previous").addEventListener("click", () => seek(frame-1));
el("next").addEventListener("click", () => seek(frame+1));
el("scrub").addEventListener("input", event => seek(Number(event.target.value)));
el("speed").addEventListener("change", () => {
  if (playing) {
    stop();
    toggle();
  }
});
el("cells").addEventListener("change", draw);
el("filter").addEventListener("change", draw);
el("file").addEventListener("change", async event => {
  const file = event.target.files[0];
  if (!file) return;
  try { load(JSON.parse(await file.text())); }
  catch (error) { report(error); }
});
document.addEventListener("keydown", event => {
  if (!replay || event.target.matches("input,button,select,a")) return;
  if (event.code === "Space") {
    event.preventDefault();
    toggle();
  } else if (event.key === "ArrowLeft" || event.key === "ArrowRight") {
    event.preventDefault();
    seek(frame + (event.key === "ArrowLeft" ? -1 : 1));
  }
});
fetch("../artifacts/data/ninja_steps.json").then(response => {
  if (!response.ok) throw Error("Could not load the default replay. Use Open replay to select a JSON file.");
  return response.json();
}).then(load).catch(report);
