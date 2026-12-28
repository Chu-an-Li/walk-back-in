// 运行：node --test src/trigger.test.ts
import assert from "node:assert/strict";
import { test } from "node:test";
import type { Recall } from "./api.ts";
import { newState, step, type Sense, type State } from "./trigger.ts";

const recall = (more: Partial<Recall>): Recall => ({ mode: "near", distance: 3, gaze_seconds: 1.5, glow: true, autoplay: false, ...more });
const sense = (more: Partial<Sense>): Sense => ({ distance: 10, angle: 90, inside: false, seen: true, aimed: false, held: false, ...more });
const run = (state: State, s: Partial<Sense>, r: Recall, seconds: number) => {
  for (let t = 0; t < seconds - 1e-9; t += 0.1) state = step(state, sense(s), r, 0.1);
  return state;
};

test("走近才出现，在边界上不闪，走远消失", () => {
  const r = recall({});
  assert.equal(run(newState(), { distance: 3.1 }, r, 2).shown, false);
  let s = run(newState(), { distance: 2.9 }, r, 0.1);
  assert.equal(s.shown, true);
  s = run(s, { distance: 3.5 }, r, 5);
  assert.equal(s.shown, true);
  assert.equal(run(s, { distance: 4.2 }, r, 0.1).shown, false);
});

test("隔着墙不出现；转进墙后一会儿才消失", () => {
  const r = recall({});
  assert.equal(run(newState(), { distance: 1, seen: false }, r, 3).shown, false);
  const s = run(newState(), { distance: 1 }, r, 0.1);
  assert.equal(run(s, { distance: 1, seen: false }, r, 1).shown, true);
  assert.equal(run(s, { distance: 1, seen: false }, r, 1.7).shown, false);
});

test("站在区域里面，不管有没有东西挡住", () => {
  assert.equal(run(newState(), { distance: 0, inside: true, seen: false }, recall({}), 0.1).shown, true);
});

test("看够时间才浮现，移开后消失", () => {
  const r = recall({ mode: "gaze" });
  let s = run(newState(), { distance: 5, angle: 2 }, r, 1.3);
  assert.equal(s.shown, false);
  s = run(s, { distance: 5, angle: 2 }, r, 0.3);
  assert.equal(s.shown, true);
  s = run(s, { distance: 5, angle: 20 }, r, 5); // 稍微偏开，还在看卡片
  assert.equal(s.shown, true);
  assert.equal(run(s, { distance: 5, angle: 60 }, r, 1.7).shown, false);
  assert.equal(run(s, { distance: 5, angle: 60, held: true }, r, 5).shown, true); // 正在播放，不打断
});

test("扫一眼、太远、隔墙，都不浮现", () => {
  const r = recall({ mode: "gaze" });
  let s = newState();
  for (let i = 0; i < 20; i++) s = run(run(s, { distance: 5, angle: 0 }, r, 0.3), { distance: 5 }, r, 0.5);
  assert.equal(s.shown, false);
  assert.equal(run(newState(), { distance: 30, angle: 0 }, r, 5).shown, false);
  assert.equal(run(newState(), { distance: 5, angle: 0, seen: false }, r, 5).shown, false);
});

test("手动关掉后，离开再回来才会再出现", () => {
  const r = recall({});
  let s: State = { ...newState(), dismissed: true };
  s = run(s, { distance: 1 }, r, 5);
  assert.equal(s.shown, false);
  s = run(s, { distance: 3.4 }, r, 0.2); // 刚走出距离就够了
  assert.equal(run(s, { distance: 1 }, r, 0.2).shown, true);
});

test("只显示光点、完全隐藏，永远不自己浮现", () => {
  for (const mode of ["click", "hidden"] as const) {
    assert.equal(run(newState(), { distance: 0, angle: 0, inside: true, aimed: true }, recall({ mode }), 5).shown, false);
  }
});
