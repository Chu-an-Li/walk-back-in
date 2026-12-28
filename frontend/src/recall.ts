// 回忆模式：走近或看着某个位置时，让记忆像卡片一样浮现在它旁边。
import { t } from "./i18n";
import type { Place, Placed, Recall } from "./api";
import { h } from "./dom";
import { GAZE_RANGE, newState, step, type State } from "./trigger";
import type { World } from "./world";

const MOST_CARDS = 3; // 同时最多几张卡片，免得挡住画面
const GAP = 24; // 对话框离光点多远
const CHECK_EVERY = 0.12; // 每隔多少秒判断一次

type Side = "up" | "right" | "left" | "down";

interface Card {
  box: HTMLElement;
  body: HTMLElement;
  place: Place;
  side: Side; // 上次放在光点的哪一边
  memories: Placed[]; // 这时该出现的几条，按光球里的顺序
  now: string; // 正在显示哪一条（placed_id）
  pager: HTMLElement;
}

interface Source {
  places: () => Place[];
  memories: (place: string) => Placed[]; // 没删除的
  recall: (memory: Placed) => Recall;
  name: (place: string) => string; // 鼠标移到光点上时显示的字，空的就不显示
  content: (memory: Placed) => HTMLElement; // 标题、文字、媒体
  open: (place: string) => void;
}

export class RecallLayer {
  readonly element = h("div", { className: "cards3d" });
  private tip = h("div", { className: "tip", hidden: true });
  private tipPlace: Place | null = null;
  private cross = h("div", { className: "cross" });
  private states = new Map<string, State>();
  private cards = new Map<string, Card>();
  private waited = 0;
  private paused = false;

  constructor(private world: World, private source: Source) {
    world.onTick = (seconds) => {
      this.waited += seconds;
      if (this.waited < CHECK_EVERY) return;
      this.check(this.waited);
      this.waited = 0;
    };
    world.onDraw = () => this.place();
    world.onHover = (id) => {
      const name = id && !this.cards.has(id) ? this.source.name(id) : "";
      this.tipPlace = name ? this.source.places().find((p) => p.id === id)! : null;
      this.tip.textContent = name;
      this.place();
    };
    this.element.append(this.cross, this.tip);
  }

  /** 右侧面板打开时先收起卡片。 */
  set hidden(value: boolean) {
    this.paused = value;
    this.look(0);
    if (value) for (const id of [...this.cards.keys()]) this.remove(id);
  }

  /** 用户点 ✕ 收起了卡片，走开再回来之前不再弹出。 */
  dismiss(place: string) {
    for (const memory of this.source.memories(place)) this.states.set(memory.placed_id, { ...newState(), dismissed: true });
    this.remove(place);
  }

  /** 设置或记忆改过之后，从头判断。 */
  reset() {
    this.states.clear();
    for (const id of [...this.cards.keys()]) this.remove(id);
  }

  /** 屏幕中间的金圈画了多少，从 0 到 1。 */
  private look(part: number) {
    this.cross.classList.toggle("looking", part > 0);
    this.cross.style.setProperty("--look", String(part));
  }

  private check(seconds: number) {
    if (this.paused) return;
    let center: number | null | undefined; // 需要时才算一次
    let looking = 0;
    const wanted: { place: Place; memories: Placed[]; distance: number }[] = [];
    for (const place of this.source.places()) {
      const memories = this.source.memories(place.id)
        .map((memory) => ({ memory, recall: this.source.recall(memory) }))
        .filter(({ recall }) => recall.mode === "near" || recall.mode === "gaze");
      if (!memories.length) continue;
      const measured = this.world.measure(place);
      const reach = Math.max(...memories.map(({ recall }) => (recall.mode === "near" ? recall.distance : GAZE_RANGE)));
      // 太远的不用算有没有墙，省力气
      const seen = measured.distance <= reach * 1.3 + 0.3 && this.world.sees(place);
      if (seen && place.object && center === undefined) center = this.world.centerNode();
      const aimed = !!place.object && center === place.object.node_index;
      const card = this.cards.get(place.id);
      const held = !!card && (card.box.matches(":hover") || [...card.box.querySelectorAll<HTMLMediaElement>("audio, video")].some((m) => !m.paused));

      const shown: Placed[] = [];
      let progress = 0;
      for (const { memory, recall } of memories) {
        const state = step(this.states.get(memory.placed_id) ?? newState(), { ...measured, seen, aimed, held }, recall, seconds);
        this.states.set(memory.placed_id, state);
        if (state.shown) shown.push(memory);
        else if (recall.mode === "gaze") progress = Math.max(progress, state.gaze / recall.gaze_seconds);
      }
      this.world.setProgress(place.id, shown.length ? 0.5 : progress * 0.5);
      if (!shown.length) looking = Math.max(looking, progress);
      if (shown.length) wanted.push({ place, memories: shown, distance: measured.distance });
    }
    this.look(looking);
    // 已经在显示的优先，其次近的优先
    wanted.sort((a, b) => Number(this.cards.has(b.place.id)) - Number(this.cards.has(a.place.id)) || a.distance - b.distance);
    const chosen = wanted.slice(0, MOST_CARDS);
    for (const id of [...this.cards.keys()]) if (!chosen.some((c) => c.place.id === id)) this.remove(id);
    for (const { place, memories } of chosen) this.show(place, memories);
  }

  /** 一个光球一个对话框。先显示排在最前面的一条，其余的用下面的 ‹ › 翻。 */
  private show(place: Place, memories: Placed[]) {
    const old = this.cards.get(place.id);
    if (old) {
      if (old.memories.length === memories.length && old.memories.every((m, i) => m === memories[i])) return;
      old.memories = memories;
      // 正在看的那条还在，就不换，免得看到一半被换掉
      const same = memories.find((m) => m.placed_id === old.now);
      this.turn(old, same ?? memories[0], !same);
      return;
    }
    const body = h("div", { className: "body", onscroll: () => markMore(body) });
    const step = (by: number) => {
      const at = card.memories.findIndex((m) => m.placed_id === card.now);
      this.turn(card, card.memories[(at + by + card.memories.length) % card.memories.length], true);
      (document.activeElement as HTMLElement)?.blur(); // 不然按空格会又翻一页
    };
    const pager = h("div", { className: "pager" },
      h("button", { className: "plain", title: t("上一条", "Previous"), ariaLabel: t("上一条", "Previous"), onclick: () => step(-1) }, "‹"), h("span"),
      h("button", { className: "plain", title: t("下一条", "Next"), ariaLabel: t("下一条", "Next"), onclick: () => step(1) }, "›"));
    const bubble = h("div", { className: "bubble" },
      h("button", { className: "close", title: t("收起", "Close"), ariaLabel: t("收起", "Close"), onclick: () => this.dismiss(place.id) }, "✕"),
      body,
      h("div", { className: "foot" }, pager, h("button", { className: "plain", onclick: () => this.source.open(place.id) }, t("打开 ›", "Open ›"))),
      h("span", { className: "tail" }));
    const box = h("section", { className: "card3d waiting" }, bubble);
    const card: Card = { box, body, place, side: "up", memories, now: "", pager };
    this.cards.set(place.id, card);
    this.element.append(box);
    this.turn(card, memories[0], true);
    // 等图片读好（最多一秒）再冒出来，免得出来以后忽然变高
    setTimeout(() => {
      const images = [...body.querySelectorAll("img")].map((image) => image.decode().catch(() => {}));
      void Promise.race([Promise.all(images), new Promise((done) => setTimeout(done, 1000))]).then(() => {
        this.place();
        box.classList.remove("waiting");
      });
    });
  }

  /** 翻到某一条。fresh 为 false 时只更新页码。 */
  private turn(card: Card, memory: Placed, fresh: boolean) {
    card.now = memory.placed_id;
    card.pager.hidden = card.memories.length < 2;
    card.pager.querySelector("span")!.textContent = `${card.memories.indexOf(memory) + 1} / ${card.memories.length}`;
    if (fresh) {
      stop(card.body);
      const part = this.source.content(memory);
      card.body.replaceChildren(part);
      card.body.scrollTop = 0;
      card.box.firstElementChild!.classList.toggle("untitled", !memory.title);
      for (const media of part.querySelectorAll("img, video")) for (const kind of ["load", "loadedmetadata"]) media.addEventListener(kind, () => this.place());
      if (this.source.recall(memory).autoplay) autoplay(part);
    }
    this.place();
  }

  private remove(id: string) {
    const card = this.cards.get(id);
    if (!card) return;
    this.cards.delete(id);
    stop(card.box);
    card.box.classList.add("leaving");
    setTimeout(() => card.box.remove(), 250);
  }

  /** 让对话框跟着它的光点走。 */
  private place() {
    const { clientWidth: width, clientHeight: height } = this.element;
    const top = 70; // 上面留给工具栏
    const clamp = (value: number, low: number, high: number) => Math.min(Math.max(value, low), Math.max(low, high));

    const tipAt = this.tipPlace && !this.cards.has(this.tipPlace.id) ? this.world.project(this.tipPlace.position) : null;
    this.tip.hidden = !tipAt;
    if (tipAt) this.tip.style.transform = `translate(${Math.round(tipAt.x)}px, ${Math.round(tipAt.y - 22)}px) translate(-50%, -100%)`;

    const taken: { x: number; y: number; w: number; h: number }[] = [];
    for (const card of this.cards.values()) {
      const { box } = card;
      const at = this.world.project(card.place.position);
      const outside = !at || at.x < -40 || at.x > width + 40 || at.y < -40 || at.y > height + 40;
      box.classList.toggle("outside", outside);
      if (outside) continue;
      markMore(card.body);
      const w = box.offsetWidth;
      const tall = box.offsetHeight;
      // 最好在光点上方；放不下，或会盖住别的对话框，才换到旁边。cost 越小越好。
      const wanted: [Side, number, number][] = [
        ["up", at.x - w / 2, at.y - tall - GAP], ["right", at.x + GAP, at.y - tall / 2],
        ["left", at.x - w - GAP, at.y - tall / 2], ["down", at.x - w / 2, at.y + GAP]];
      const spots = wanted.map(([side, wantX, wantY], order) => {
        const x = clamp(wantX, 12, width - w - 12);
        const y = clamp(wantY, top, height - tall - 16);
        const overlap = taken.reduce((sum, t) =>
          sum + Math.max(0, Math.min(x + w, t.x + t.w) - Math.max(x, t.x)) * Math.max(0, Math.min(y + tall, t.y + t.h) - Math.max(y, t.y)), 0);
        const pushed = side === "up" || side === "down" ? Math.abs(y - wantY) : Math.abs(x - wantX); // 会压到光点多少
        const cost = overlap + pushed * 300 + order * 1500 - (side === card.side ? 3000 : 0); // 上次在哪边就尽量还在哪边，免得跳来跳去
        return { side, x, y, w, h: tall, cost };
      });
      const best = spots.reduce((a, b) => (b.cost < a.cost ? b : a));
      card.side = best.side;
      taken.push(best);
      const upright = best.side === "up" || best.side === "down";
      const tail = upright ? clamp(at.x - best.x, 24, w - 24) : clamp(at.y - best.y, 24, tall - 24);
      box.dataset.side = best.side;
      box.style.setProperty("--tail", `${tail}px`);
      box.style.setProperty("--from", { up: `${tail}px 100%`, down: `${tail}px 0`, right: `0 ${tail}px`, left: `100% ${tail}px` }[best.side]);
      box.style.transform = `translate(${Math.round(best.x)}px, ${Math.round(best.y)}px)`;
    }
  }
}

/** 内容太长、还没滚到底时，下边缘变淡。 */
function markMore(body: HTMLElement) {
  body.classList.toggle("more", body.scrollHeight - body.scrollTop - body.clientHeight > 4);
}

function stop(box: HTMLElement) {
  for (const media of box.querySelectorAll<HTMLMediaElement>("audio, video")) media.pause();
}

/** 播放里面的第一个声音或视频。别的正在播放时不抢；浏览器不允许时，用户可以自己点播放。 */
export function autoplay(box: HTMLElement) {
  if ([...document.querySelectorAll<HTMLMediaElement>("audio, video")].some((m) => !m.paused)) return;
  box.querySelector<HTMLMediaElement>("audio, video")?.play().catch(() => {});
}

const MODES: [Recall["mode"], string, string][] = [
  ["near", t("走近时浮现", "Appear when I come near"), t("走到附近，记忆自己出现；走远就消失。", "Walk close and the memory appears by itself. Walk away and it fades.")],
  ["gaze", t("看一会儿后浮现", "Appear when I look for a while"), t("把屏幕中间的小圆点对准它，停一会儿就出现。", "Point the small dot in the middle of the screen at it and wait a moment.")],
  ["click", t("只显示光点", "Show only a light"), t("点一下光点才打开。", "Click the light to open it.")],
  ["hidden", t("完全隐藏", "Hide completely"), t("场景里看不出来，只能从“记忆列表”找到。", "Nothing shows in the scene. You can only find it in “Memories”.")],
];

export const modeName = (recall: Recall) => MODES.find(([mode]) => mode === recall.mode)![1];

let formNumber = 0;

/** 出现方式的设置表。返回网页元素，每次改动都会叫一声 changed。 */
export function recallForm(start: Recall, changed: (recall: Recall) => void): HTMLElement {
  const value = { ...start };
  const group = `mode${++formNumber}`;
  const slider = (key: "distance" | "gaze_seconds", min: number, max: number, by: number, words: (v: number) => string) => {
    const label = h("span", {}, words(value[key]));
    const input = h("input", { type: "range", min: String(min), max: String(max), step: String(by), value: String(value[key]) });
    input.oninput = () => { value[key] = Number(input.value); label.textContent = words(value[key]); changed({ ...value }); };
    return h("label", {}, label, input);
  };
  const toggle = (key: "glow" | "autoplay", words: string) => {
    const input = h("input", { type: "checkbox", checked: value[key] });
    input.onchange = () => { value[key] = input.checked; changed({ ...value }); };
    return h("label", { className: "check" }, input, words);
  };
  const distance = slider("distance", 0.5, 20, 0.5, (v) => t(`离它 ${v} 米以内`, `Within ${v} m`));
  const seconds = slider("gaze_seconds", 0.5, 5, 0.5, (v) => t(`看 ${v} 秒`, `Look for ${v} s`));
  const glow = toggle("glow", t("浮现之前，先显示一个淡淡的光点", "Show a faint light before it appears"));
  const draw = () => {
    distance.hidden = value.mode !== "near";
    seconds.hidden = value.mode !== "gaze";
    glow.hidden = value.mode !== "near" && value.mode !== "gaze";
  };
  const modes = MODES.map(([mode, name, words]) => {
    const input = h("input", { type: "radio", name: group, checked: mode === value.mode });
    input.onchange = () => { value.mode = mode; draw(); changed({ ...value }); };
    return h("label", { className: "check mode" }, input, h("span", {}, name, h("small", {}, words)));
  });
  draw();
  return h("div", { className: "recall" }, ...modes, distance, seconds, glow, toggle("autoplay", t("出现时自动播放声音和视频", "Play sound and video automatically when it appears")));
}
