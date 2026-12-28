// 判断一条记忆该不该浮现。只有计算，没有画面，方便自动测试。
import type { Recall } from "./api.ts";

export const GAZE_ANGLE = 6; // 看的方向偏多少度以内，算“看着它”
const GAZE_LEAVE = 30; // 偏过这个角度，算“不看了”
export const GAZE_RANGE = 15; // 太远的不算（米）
const LINGER = 1.5; // 不看了或被墙挡住之后，再留多少秒才消失

export interface Sense {
  distance: number;
  angle: number; // 看的方向偏了多少度
  inside: boolean; // 人是不是站在这片区域里面
  seen: boolean; // 中间没有隔着墙
  aimed: boolean; // 屏幕正中央正对着这个物体
  held: boolean; // 用户正在用这张卡片（鼠标在上面，或正在播放）
}

export interface State {
  shown: boolean;
  gaze: number; // 已经看了多少秒
  away: number; // 已经离开多少秒
  dismissed: boolean; // 用户手动关掉了，离开之前不再弹
}

export const newState = (): State => ({ shown: false, gaze: 0, away: 0, dismissed: false });

export function step(state: State, sense: Sense, recall: Recall, seconds: number): State {
  if (recall.mode === "click" || recall.mode === "hidden") return newState();
  let { shown, gaze, away, dismissed } = state;
  const visible = sense.seen || sense.inside;

  let start: boolean; // 现在满足“出现”的条件
  let stay: boolean; // 现在满足“继续留着”的条件（宽松一点，免得在边界上闪）
  let gone = false; // 走远了，马上消失
  if (recall.mode === "near") {
    start = visible && sense.distance <= recall.distance;
    gone = sense.distance > recall.distance * 1.25 + 0.3;
    stay = visible && !gone;
  } else {
    const looking = visible && sense.distance <= GAZE_RANGE && (sense.aimed || sense.angle <= GAZE_ANGLE);
    // 移开眼睛时慢慢减少，手抖一下不用从头再来
    gaze = looking ? Math.min(gaze + seconds, recall.gaze_seconds) : Math.max(0, gaze - seconds * 2);
    start = gaze >= recall.gaze_seconds;
    gone = sense.distance > GAZE_RANGE * 1.25;
    stay = visible && !gone && (looking || sense.angle <= GAZE_LEAVE);
  }

  away = stay || (sense.held && !gone) ? 0 : away + seconds;
  const left = gone || away >= LINGER;
  if (dismissed) {
    // 走出浮现的距离就算离开了，不用走很远（小房间里也走得到）
    if (left || (recall.mode === "near" && sense.distance > recall.distance + 0.3)) dismissed = false;
    return { shown: false, gaze: 0, away, dismissed };
  }
  shown = shown ? !left : start;
  if (!shown && left) away = LINGER; // 不用一直加下去
  if (!shown && state.shown) gaze = 0;
  return { shown, gaze, away, dismissed };
}
