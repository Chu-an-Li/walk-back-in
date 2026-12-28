// 走进一个源流之后的界面：工具栏、右侧面板、添加和查看记忆。
import { listOf, num, t, when } from "./i18n";
import { api, type Candidate, type LibraryMemory, type NewPlace, type OpenedDwelling, type Place, type Placed, type Recall } from "./api";
import { ask, h, logo, message, toast } from "./dom";
import { backWithin, content, historyButton, ContentFields, coverOf, nameOf, picker, thumb, placesOf } from "./memory";
import { autoplay, modeName, recallForm, RecallLayer } from "./recall";
import { World, type Pick } from "./world";

export const SHOW_UPDATE = "show-update"; // 刚换过模型的源流，打开时先列出变动
const KEYS = [["W A S D", t("走路", "walk")], [t("拖动鼠标", "Drag"), t("转头", "look around")], [t("点击", "Click"), t("选中物体", "select an object")], ["Shift", t("跑", "run")], ["F", t("飞行（空格上升，C 下降）", "fly (Space up, C down)")], ["L", t("锁定鼠标", "lock the mouse")]];

export class DwellingScreen {
  private world: World;
  private recall: RecallLayer;
  private data!: OpenedDwelling;
  private panel = h("aside", { className: "panel", hidden: true });
  private stage = h("div", { className: "stage" });
  private tools = h("header", { className: "tools" });
  private loading = h("span", { role: "status" }, t("正在打开……", "Opening…"));
  private cover = h("div", { className: "cover" }, logo(), this.loading, h("i"));
  private help = h("footer", { className: "help" },
    h("button", { title: t("怎么操作", "Controls"), ariaLabel: t("怎么操作", "Controls"), onclick: () => { this.help.classList.toggle("off"); (document.activeElement as HTMLElement)?.blur(); } }, "?"),
    h("div", {}, ...KEYS.map(([key, what]) => h("span", {}, h("kbd", {}, key), what))));
  private updateButton = h("button", { className: "attention", hidden: true, onclick: () => void this.openUpdate() });
  private choosing: Place | null = null; // 更新模型后，正在场景里给哪个位置选新地方
  private dirty = false; // 有没有写了还没保存的内容
  private closed = false;

  constructor(app: HTMLElement, private id: string) {
    this.world = new World(this.stage);
    this.recall = new RecallLayer(this.world, {
      places: () => this.data.places,
      memories: (place) => this.alive(place),
      recall: (memory) => this.recallOf(memory),
      // 会自己浮现的记忆不提前露出名字
      name: (place) => listOf(this.alive(place).filter((m) => this.recallOf(m).mode === "click").map(nameOf)),
      content,
      open: (place) => void this.openPlace(place),
    });
    app.replaceChildren(h("div", { className: "dwelling" }, this.stage, this.recall.element, this.tools, this.panel, this.help, this.cover));
  }

  async open() {
    this.data = await api.open(this.id);
    if (this.closed) return;
    const { dwelling, objects } = this.data;
    document.title = dwelling.name;
    await this.world.load(api.modelUrl(this.id, dwelling.current_version), objects, (part) => {
      this.cover.style.setProperty("--part", String(part));
      this.loading.textContent = part < 1 ? t(`正在打开模型 ${Math.round(part * 100)}%`, `Loading the model ${Math.round(part * 100)}%`) : t("正在布置场景……", "Setting up the scene…");
    });
    if (this.closed) return;
    this.world.view = dwelling.start ?? this.world.findStart();
    this.world.onPick = (pick) => void this.picked(pick);
    this.world.onPlace = (place) => void this.openPlace(place);
    const fly = h("button", { ariaPressed: "false", onclick: () => this.world.setFlying(!this.world.isFlying) }, t("飞行", "Fly"));
    this.world.onFly = (on) => { fly.ariaPressed = String(on); fly.textContent = on ? t("飞行中", "Flying") : t("飞行", "Fly"); };
    this.tools.append(
      h("div", {}, h("a", { className: "button", href: "#/", title: t("返回首页", "Back to the home page"), ariaLabel: t("返回首页", "Back to the home page") }, "←"), h("strong", {}, dwelling.name)),
      h("div", {}, h("button", { onclick: () => void this.openList() }, t("记忆列表", "Memories")), this.updateButton,
      h("button", { onclick: () => void this.addHere() }, t("放在我站的地方", "Place where I stand")),
      h("button", { onclick: () => void this.openSettings() }, t("出现方式", "How memories appear")),
      h("button", { onclick: () => void this.saveStart() }, t("把这里设为起点", "Start from here")),
      fly));
    this.refreshMarkers();
    if (sessionStorage.getItem(SHOW_UPDATE) === this.id) {
      sessionStorage.removeItem(SHOW_UPDATE);
      void this.openUpdate();
    }
    this.cover.classList.add("gone");
    setTimeout(() => this.cover.remove(), 700);
    setTimeout(() => this.help.classList.add("off"), 15000); // 操作说明看一会儿就收起，点 ? 再打开
    // 点过按钮后把焦点还给画面，不然按空格会又按一次按钮
    this.tools.addEventListener("click", () => (document.activeElement as HTMLElement)?.blur());
  }

  dispose() {
    this.closed = true;
    this.world.dispose();
  }

  get hasUnsaved() {
    return this.dirty;
  }

  async canLeave() {
    if (this.dirty && !(await ask(t("这条记忆还没有保存。", "This memory hasn't been saved yet."), t("不保存，离开", "Leave without saving"), t("继续写", "Keep writing")))) return false;
    this.dirty = false;
    return true;
  }

  // ---------- 小工具 ----------

  private alive(place: string) {
    return this.data.memories.filter((m) => m.place_id === place && !m.deleted_at && !m.removed_at);
  }

  /** 这条记忆实际用的出现方式：光球统一设置的最优先，其次是它自己的，都没有就跟随源流。 */
  private recallOf(memory: Placed): Recall {
    return this.placeOf(memory.place_id)?.recall ?? memory.recall ?? this.data.dwelling.recall;
  }

  private placeOf(id: string) {
    return this.data.places.find((p) => p.id === id);
  }

  /** 在场景里能找到的记忆，不包括“完全隐藏”的。 */
  private visible(place: string) {
    return this.alive(place).filter((m) => this.recallOf(m).mode !== "hidden");
  }

  private refreshMarkers() {
    const bright = (m: Placed) => this.recallOf(m).mode === "click";
    const shown = this.data.places.filter((p) => this.visible(p.id).some((m) => bright(m) || this.recallOf(m).glow));
    // 更新模型后还没对上的，也用淡淡的光
    this.world.setPlaces(shown, new Set(shown.filter((p) => p.unsure || !this.visible(p.id).some(bright)).map((p) => p.id)));
    const waiting = this.unsure.length;
    this.updateButton.hidden = !waiting;
    this.updateButton.textContent = t(`待确认 ${waiting}`, `To review ${waiting}`);
  }

  /** 一条记忆变了。它也放在这里的别的位置时，那边的内容一起换。 */
  private replace(memory: Placed) {
    const { title, text, files, updated_at, deleted_at } = memory;
    this.data.memories = this.data.memories.map((m) =>
      m.placed_id === memory.placed_id ? memory : m.id === memory.id ? { ...m, title, text, files, updated_at, deleted_at } : m);
    this.refreshMarkers();
  }

  /** 重新读一遍记忆，让“还放在哪里”保持准确。 */
  private async sync() {
    try {
      const { places, memories, dwelling } = await api.open(this.id);
      if (this.closed) return;
      if (dwelling.current_version !== this.data.dwelling.current_version) {
        toast(t("这个源流在别的窗口里换过模型了，请刷新网页。", "The model of this dwelling was changed in another window. Please reload the page."));
        return;
      }
      Object.assign(this.data, { places, memories });
      this.refreshMarkers();
    } catch {
      // 没读到也不要紧，下次打开会是新的
    }
  }

  private show(title: string, ...content: (Node | string)[]) {
    this.choosing = null;
    this.panel.hidden = false;
    this.recall.hidden = true;
    this.panel.replaceChildren(
      h("div", { className: "row head" }, h("h2", {}, title), h("button", { className: "close", onclick: () => void this.close(), title: t("关闭", "Close"), ariaLabel: t("关闭", "Close") }, "✕")),
      ...content);
    this.panel.scrollTop = 0;
  }

  private async close() {
    if (!(await this.canLeave())) return;
    this.choosing = null;
    this.panel.hidden = true;
    this.panel.replaceChildren(); // 顺便停掉正在播放的声音
    this.recall.hidden = false;
    this.world.showObject(null);
    this.world.showRegion(null);
  }

  private async saveStart() {
    try {
      await api.setStart(this.id, this.world.view);
      toast(t("已保存。下次会从这里开始。", "Saved. Next time you will start from here."));
    } catch (error) {
      toast(message(error));
    }
  }

  // ---------- 选位置 ----------

  private async picked(pick: Pick | null) {
    if (this.choosing) return this.chosen(this.choosing, pick);
    if (!pick) return this.close();
    if (!(await this.canLeave())) return;
    const object = this.data.objects.find((o) => o.node_index === pick.node_index)!;
    this.world.showRegion(null);
    this.world.showObject(pick.node_index);
    const name = object.name || t("没有名字的物体", "Unnamed object");
    const common = { position: pick.position, view: this.world.view, model_version: this.data.dwelling.current_version };
    const here = this.data.places.filter((p) => p.object?.node_index === pick.node_index && this.visible(p.id).length);
    const size = object.box_min && object.box_max ? object.box_max.map((v, i) => v - object.box_min![i]) : [0, 0, 0];
    const whole = Math.max(...this.data.summary.size);
    const huge = Math.max(...size) > Math.max(5, whole * 0.5);

    this.show(t("放在哪里？", "Where should it go?"),
      h("p", {}, t("选中了：", "Selected: "), h("strong", {}, name)),
      h("p", { className: "hint" }, object.path.join(" › ") + (object.palace_id ? "" : t("（没有 ID）", " (no ID)"))),
      ...(huge ? [h("p", { className: "warning" }, t("这个物体很大，建议放在“这个点”上。", "This object is very large. It may be better to use “this point”."))] : []),
      h("button", { className: "main", onclick: () => this.write({ ...common, kind: "object", label: name, node_index: pick.node_index }) }, t("放在这个物体上", "Place on this object")),
      h("button", { onclick: () => this.write({ ...common, kind: "point", label: t(`${name}旁边`, `Beside ${name}`), radius: 0 }) }, t("放在这个点或这片区域", "Place at this point or area")),
      ...(here.length ? [h("h3", {}, t("这个物体上已经有", "Already on this object")), ...here.map((p) => this.placeButton(p))] : []));
  }

  private async addHere() {
    if (!(await this.canLeave())) return;
    const view = this.world.view;
    const [x, y, z] = view.position;
    this.world.showObject(null);
    this.write({ kind: "point", label: "", position: [x, y + 1.2, z], radius: 1, view, model_version: this.data.dwelling.current_version });
  }

  // ---------- 写和改 ----------

  /** 添加或修改记忆。target 是新位置、已有位置，或要修改的那条记忆。 */
  private write(target: NewPlace | Place | Placed) {
    const memory = "place_id" in target ? target : null;
    const oldPlace = "id" in target && !memory ? (target as Place) : null;
    const newPlace = !memory && !oldPlace ? ({ ...target } as NewPlace) : null;
    const status = h("p", { className: "warning", role: "alert" });
    const save = h("button", { className: "main", type: "submit" }, t("保存", "Save"));
    const fields = new ContentFields(memory, () => { this.dirty = true; });

    // 写新的，还是从记忆库里选一条已有的
    let chosen: LibraryMemory | null = null;
    let picking = false;
    const pickBox = h("div", { hidden: true });
    const tab = (words: string, pick: boolean): HTMLButtonElement => h("button", { type: "button", ariaPressed: String(!pick), onclick: () => turn(pick) }, words);
    const tabs = [tab(t("写新的", "Write a new one"), false), tab(t("从记忆库选", "From the Memory Library"), true)];
    const turn = (pick: boolean) => {
      picking = pick;
      tabs.forEach((t, i) => { t.ariaPressed = String((i === 1) === pick); });
      fields.element.hidden = pick;
      pickBox.hidden = !pick;
      status.textContent = "";
      if (pick && !pickBox.childElementCount) {
        const here = new Set(oldPlace ? this.alive(oldPlace.id).map((m) => m.id) : []);
        pickBox.append(picker(here, (m) => { chosen = m; this.dirty = true; status.textContent = ""; }));
      }
    };

    // 出现方式：跟随源流，或这一条自己设置
    let own: Recall | null = memory?.recall ?? null;
    const recallBox = h("div");
    const follow = h("input", { type: "checkbox", checked: !own });
    const drawRecall = () => recallBox.replaceChildren(...(own ? [recallForm(own, (value) => { own = value; this.dirty = true; })] : []));
    follow.onchange = () => { own = follow.checked ? null : { ...this.data.dwelling.recall }; this.dirty = true; drawRecall(); };
    drawRecall();
    const ruled = (oldPlace ?? (memory && this.placeOf(memory.place_id)))?.recall;
    const recallPart = ruled ? h("p", { className: "hint" }, t(`怎么出现：这个光球统一设成了“${modeName(ruled)}”。想改，在光球的“顺序和出现方式”里改。`, `How it appears: this light is set to “${modeName(ruled)}” for all its memories. To change that, open “Order and appearance” on the light.`)) : h("fieldset", {}, h("legend", {}, t("怎么出现", "How it appears")),
      h("label", { className: "check" }, follow, t(`跟随整个源流（现在是：${modeName(this.data.dwelling.recall)}）`, `Same as the whole dwelling (now: ${modeName(this.data.dwelling.recall)})`)), recallBox);

    const placeFields: HTMLElement[] = [];
    if (newPlace) {
      const label = h("input", { type: "text", maxLength: 100, value: newPlace.label, placeholder: t("比如：窗边、二楼走廊", "For example: by the window, upstairs hallway") });
      label.oninput = () => { newPlace.label = label.value; this.dirty = true; };
      placeFields.push(h("label", {}, t("位置名称", "Place name"), label));
      if (newPlace.kind === "point") {
        const words = h("span");
        const range = h("input", { type: "range", min: "0", max: "10", step: "0.5", value: String(newPlace.radius) });
        const draw = () => {
          newPlace.radius = Number(range.value);
          words.textContent = newPlace.radius ? t(`一片区域，半径 ${newPlace.radius} 米`, `An area with a radius of ${newPlace.radius} m`) : t("只是一个点", "Just a point");
          this.world.showRegion(newPlace.position, newPlace.radius);
        };
        range.oninput = () => { this.dirty = true; draw(); };
        draw();
        placeFields.push(h("label", {}, t("范围", "Size"), range, words));
      }
    }

    const shared = memory?.elsewhere.length ? h("p", { className: "hint" }, t(`这条记忆还放在${listOf(memory.elsewhere)}。改了内容，那里也会一起变；“怎么出现”只管这里。`, `This memory is also in ${listOf(memory.elsewhere)}. If you change the content, it changes there too. “How it appears” only applies here.`)) : null;
    const form = h("form", {}, ...placeFields, memory ? null : h("div", { className: "tabs" }, ...tabs), shared,
      fields.element, pickBox, recallPart, status,
      h("div", { className: "row" }, save, h("button", { type: "button", onclick: () => void this.close() }, t("取消", "Cancel"))));
    fields.acceptDrop(fields.element);
    form.onsubmit = async (event) => {
      event.preventDefault();
      if (save.disabled) return;
      if (picking && !chosen) { status.textContent = t("请先选一条记忆。", "Please choose a memory first."); return; }
      if (picking && !fields.empty && !(await ask(t("“写新的”那边写了内容，还没有保存。", "You wrote something under “Write a new one” that hasn't been saved."), t("不要了，放选中的这条", "Drop it and place the chosen memory"), t("回去看看", "Go back and look")))) { turn(false); return; }
      save.disabled = true;
      status.textContent = t("正在保存……", "Saving…");
      try {
        let place: string;
        if (memory) {
          const result = await api.editPlaced(this.id, memory.placed_id, { ...fields.data, recall: own, updated_at: memory.updated_at }, fields.added);
          if (this.closed) return;
          this.replace(result);
          place = result.place_id;
        } else {
          const what = picking ? { memory_id: chosen!.id } : fields.data;
          const result = await api.add(this.id, { ...what, recall: own, ...(oldPlace ? { place_id: oldPlace.id } : { place: newPlace }) }, picking ? [] : fields.added);
          if (this.closed) return;
          if (!oldPlace) this.data.places.push(result.place);
          this.data.memories = [...this.data.memories.filter((m) => m.placed_id !== result.memory.placed_id), result.memory];
          place = result.place.id;
          if (picking) void this.sync();
        }
        this.dirty = false;
        this.refreshMarkers();
        toast(t("已保存。", "Saved."));
        this.recall.reset(); // 刚改过设置，关掉面板就能看到效果
        await this.openPlace(place, true);
      } catch (error) {
        // 出错时表单原样留着，写的内容不会丢
        status.textContent = message(error);
        save.disabled = false;
      }
    };
    this.show(memory ? t("修改记忆", "Edit memory") : oldPlace ? t(`在“${oldPlace.label}”再加一条`, `Add another to “${oldPlace.label}”`) : t("放一条记忆", "Place a memory"), form);
    fields.title.focus();
  }

  // ---------- 看 ----------

  /** 整个源流的默认出现方式。 */
  private async openSettings() {
    if (!(await this.canLeave())) return;
    this.world.showObject(null);
    this.world.showRegion(null);
    let value = { ...this.data.dwelling.recall };
    const own = this.data.memories.filter((m) => !m.deleted_at && !m.removed_at && (m.recall || this.placeOf(m.place_id)?.recall)).length;
    const status = h("p", { className: "warning", role: "alert" });
    const save = h("button", { className: "main" }, t("保存", "Save"));
    save.onclick = async () => {
      save.disabled = true;
      try {
        this.data.dwelling.recall = await api.setRecall(this.id, value);
        this.dirty = false;
        this.recall.reset();
        this.refreshMarkers();
        await this.close();
        toast(t("已保存。走一走，看看效果。", "Saved. Walk around and see how it feels."));
      } catch (error) {
        status.textContent = message(error);
        save.disabled = false;
      }
    };
    this.show(t("记忆怎么出现", "How memories appear"),
      h("p", { className: "hint" }, t("这是整个源流的默认方式。想让某条记忆不一样，打开它，点“修改”，单独设置。", "This is the default for the whole dwelling. To make one memory different, open it, click “Edit” and set it there.")),
      recallForm(value, (next) => { value = next; this.dirty = true; }),
      ...(own ? [h("p", { className: "hint" }, t(`有 ${own} 条记忆用自己的、或光球统一的设置，不会跟着变。`, `${num(own, "memory uses", "memories use")} their own setting or the setting of their light, and won't change with this.`))] : []),
      status, save);
  }

  private placeButton(place: Place) {
    return h("button", { className: "place", onclick: () => void this.openPlace(place.id) },
      t(`${place.label}（${this.visible(place.id).length} 条）`, `${place.label} (${num(this.visible(place.id).length, "memory", "memories")})`));
  }

  /** 打开一个位置。从列表进来时 all 为 true，连“完全隐藏”的也显示。 */
  private async openPlace(id: string, all = false) {
    if (!(await this.canLeave())) return;
    const place = this.data.places.find((p) => p.id === id)!;
    this.world.showObject(place.object?.node_index ?? null);
    this.world.showRegion(place.kind === "point" && place.radius ? place.position : null, place.radius);
    const cards = (all ? this.alive(id) : this.visible(id)).map((m) => ({ memory: m, card: this.memoryCard(m) }));
    this.show(place.label,
      h("button", { className: "plain past arrange", onclick: () => void this.arrange(place) }, t("顺序和出现方式", "Order and appearance")),
      place.unsure ? h("div", { className: "notice" }, h("p", {}, place.unsure === "lost" ? t("新模型里没找到它，先留在原来的位置。", "It wasn't found in the new model, so it stays where it was for now.") : t("更新模型后，拿不准它在哪里，先留在原来的位置。", "After the model update it isn't clear where this belongs, so it stays where it was for now.")),
        h("button", { onclick: () => this.settle(place) }, t("看一下，选位置", "Review and choose a place"))) : "",
      ...cards.map((c) => c.card),
      h("button", { onclick: () => this.write(place) }, t("在这里再加一条", "Add another here")));
    const first = cards.find((c) => this.recallOf(c.memory).autoplay && c.card.querySelector("audio, video"));
    if (first) autoplay(first.card);
  }

  /** 光球的设置：里面记忆的顺序，和要不要统一出现方式。 */
  private async arrange(place: Place) {
    if (!(await this.canLeave())) return;
    let order = this.alive(place.id);
    let shared: Recall | null = place.recall ?? null;
    let last: Recall = shared ?? { ...(order[0] ? this.recallOf(order[0]) : this.data.dwelling.recall) };

    const list = h("ol", { className: "order" });
    const move = (from: number, to: number) => {
      if (to < 0 || to >= order.length || from === to) return;
      order.splice(to, 0, ...order.splice(from, 1));
      this.dirty = true;
      draw();
    };
    let dragged = -1;
    const draw = () => list.replaceChildren(...order.map((m, i) => {
      const arrow = (by: number, sign: string, words: string) => h("button", { type: "button", title: words, ariaLabel: t(`${words}：${nameOf(m)}`, `${words}: ${nameOf(m)}`), disabled: i + by < 0 || i + by >= order.length,
        onclick: () => { move(i, i + by); list.children[i + by].querySelectorAll("button")[by < 0 ? 0 : 1].focus(); } }, sign);
      const row = h("li", { className: "memo", draggable: true }, h("span", { className: "grip", ariaHidden: "true" }, "⠿"), thumb(coverOf(m)),
        h("div", {}, h("strong", {}, nameOf(m)), h("small", {}, i ? "" : t("最先显示", "Shown first"))), arrow(-1, "↑", t("上移", "Move up")), arrow(1, "↓", t("下移", "Move down")));
      row.ondragstart = (e) => { dragged = i; e.dataTransfer!.effectAllowed = "move"; row.classList.add("dragging"); };
      row.ondragover = (e) => { if (dragged >= 0) { e.preventDefault(); row.classList.toggle("before", dragged > i); row.classList.toggle("after", dragged < i); } };
      row.ondragleave = () => row.classList.remove("before", "after");
      row.ondrop = (e) => { e.preventDefault(); if (dragged >= 0) move(dragged, i); };
      row.ondragend = () => { dragged = -1; draw(); };
      return row;
    }));
    draw();

    const box = h("div");
    const unify = h("input", { type: "checkbox", checked: !!shared });
    const drawRecall = () => box.replaceChildren(shared ? recallForm(shared, (value) => { shared = last = value; this.dirty = true; })
      : h("p", { className: "hint" }, t("现在各条用自己的设置，或跟随整个源流。", "Right now each memory uses its own setting, or follows the whole dwelling.")));
    unify.onchange = () => { shared = unify.checked ? last : null; this.dirty = true; drawRecall(); };
    drawRecall();

    const status = h("p", { className: "warning", role: "alert" });
    const save = h("button", { className: "main" }, t("保存", "Save"));
    save.onclick = async () => {
      save.disabled = true;
      try {
        const saved = await api.editPlace(this.id, place.id, shared, order.map((m) => m.placed_id));
        if (this.closed) return;
        this.data.places = this.data.places.map((p) => (p.id === saved.id ? saved : p));
        // 和后台一样：这几条按新顺序放回原来占的格子
        const next = order.values();
        const ids = new Set(order.map((m) => m.placed_id));
        this.data.memories = this.data.memories.map((m) => (ids.has(m.placed_id) ? next.next().value! : m));
        this.dirty = false;
        this.recall.reset();
        this.refreshMarkers();
        toast(t("已保存。", "Saved."));
        await this.openPlace(place.id, true);
      } catch (error) {
        status.textContent = message(error);
        save.disabled = false;
      }
    };
    this.show(place.label,
      h("h3", {}, t("顺序", "Order")), h("p", { className: "hint" }, t("拖动，或点箭头。排在前面的先显示。", "Drag, or click the arrows. The first one is shown first.")), list,
      h("fieldset", {}, h("legend", {}, t("怎么出现", "How it appears")),
        h("label", { className: "check" }, unify, h("span", {}, t("整个光球统一设置", "One setting for the whole light"), h("small", {}, t("里面所有记忆都这样出现，以后新放进来的也一样", "Every memory in it appears this way, including ones you add later")))), box),
      status, save, h("button", { onclick: async () => { if (await this.canLeave()) await this.openPlace(place.id, true); } }, t("返回", "Back")));
  }

  private memoryCard(memory: Placed) {
    return h("article", {},
      content(memory),
      h("p", { className: "hint" }, t(`${when(memory.created_at)}　${modeName(this.recallOf(memory))}　`, `${when(memory.created_at)} · ${modeName(this.recallOf(memory))} · `),
        historyButton(memory, async (now) => { this.replace({ ...memory, ...now }); void this.sync(); await this.openPlace(memory.place_id, true); })),
      memory.elsewhere.length ? h("p", { className: "hint" }, t(`还放在：${listOf(memory.elsewhere)}`, `Also in: ${listOf(memory.elsewhere)}`)) : null,
      h("div", { className: "row" },
        h("button", { onclick: () => this.write(memory) }, t("修改", "Edit")),
        h("button", { onclick: () => void this.setRemoved(memory, true) }, t("从这里拿掉", "Remove from here")),
        h("button", { className: "danger", onclick: () => void this.deleteEverywhere(memory) }, t("全域删除", "Delete everywhere"))));
  }

  /** 从这个位置拿掉，或放回来。记忆一直在记忆库里。 */
  private async setRemoved(memory: Placed, removed: boolean) {
    try {
      this.replace(await api.setRemoved(this.id, memory.placed_id, removed));
      void this.sync();
      await (this.alive(memory.place_id).length ? this.openPlace(memory.place_id, true) : this.close());
      if (removed) toast(t("已从这里拿掉，记忆还在记忆库里。", "Removed from here. The memory is still in the Memory Library."), { label: t("放回", "Put back"), run: () => void this.setRemoved(memory, false) });
    } catch (error) {
      toast(message(error));
    }
  }

  /** 从记忆库删除，所有源流里都看不到了。先写明它放在哪里，再请用户确认。 */
  private async deleteEverywhere(memory: Placed) {
    try {
      const { memories, broken, keep } = await api.memories(); // 别的窗口可能刚放过，所以现查
      const uses = memories.find((m) => m.id === memory.id)?.uses ?? [];
      const { count, list } = placesOf(uses);
      const unsure = broken.length ? t(`另外有源流读不出来（${listOf(broken)}），不知道它有没有用到。`, `Some dwellings can't be read (${listOf(broken)}), so it isn't known whether they use it.`) : "";
      if (!(await ask([h("p", {}, t(`全域删除“${nameOf(memory)}”吗？`, `Delete “${nameOf(memory)}” everywhere?`)), h("p", {}, t("它现在放在 ", "It is in "), count, t(" 个位置，都会一起消失。", uses.length === 1 ? " place, and will disappear from there. " : " places, and will disappear from all of them. "), unsure), list,
        h("p", {}, t(`${backWithin(keep)}在记忆库最下面找回，各处的位置、顺序和出现方式都会恢复。${keep.days ? "过期就真正清空，找不回来了。" : ""}`, `${backWithin(keep)} restore it at the bottom of the Memory Library, with every place, order and way of appearing.${keep.days ? " After that it is erased for good." : ""}`))], t("全域删除", "Delete everywhere"), t("取消", "Cancel")))) return;
      const gone = { ...memory, ...(await api.setDeleted(memory, true)) };
      if (this.closed) return;
      this.replace(gone);
      await (this.alive(memory.place_id).length ? this.openPlace(memory.place_id, true) : this.close());
      toast(t(`已全域删除“${nameOf(memory)}”。`, `“${nameOf(memory)}” deleted everywhere.`), { label: t("撤销", "Undo"), run: () => void this.restore(gone) });
    } catch (error) {
      toast(message(error));
    }
  }

  /** 从记忆库里找回删掉的。 */
  private async restore(memory: Placed) {
    try {
      this.replace({ ...memory, ...(await api.setDeleted(memory, false)) });
      await (memory.removed_at ? this.openList() : this.openPlace(memory.place_id, true));
    } catch (error) {
      toast(message(error));
    }
  }

  // ---------- 更新模型之后 ----------

  /** 还没对上、里面又有记忆的位置。 */
  private get unsure() {
    return this.data.places.filter((p) => p.unsure && this.alive(p.id).length);
  }

  private names(place: Place) {
    return h("p", { className: "hint" }, listOf(this.alive(place.id).map(nameOf)));
  }

  /** 列出最近一次更新的全部变动，可以逐条改，也可以整个撤销。 */
  private async openUpdate() {
    if (!(await this.canLeave())) return;
    this.world.showObject(null);
    this.world.showRegion(null);
    const { update } = this.data;
    const used = this.data.places.filter((p) => this.alive(p.id).length);
    const waiting = used.filter((p) => p.unsure === "confirm");
    const lost = used.filter((p) => p.unsure === "lost");
    const done = used.filter((p) => !p.unsure && p.match);
    const still = (p: Place) => p.match!.status === "same" || p.match!.reasons.includes(t("位置没变", "hasn't moved"));
    const card = (p: Place) => h("article", {}, h("strong", {}, p.label), this.names(p),
      h("p", { className: "hint" }, p.match ? p.match.reasons.join(t("，", ", ")) : "", p.match?.score != null ? t(`，匹配分数 ${p.match.score.toFixed(2)}`, `, match score ${p.match.score.toFixed(2)}`) : ""),
      h("div", { className: "row" },
        p.unsure ? null : h("button", { onclick: () => this.goTo(p) }, t("走过去看", "Walk there and look")),
        h("button", { className: p.unsure ? "main" : "", onclick: () => this.settle(p) }, p.unsure ? t("选位置", "Choose a place") : t("改一下", "Change"))));
    const group = (title: string, list: Place[], open: boolean, note = "") => (list.length ? [h("details", { className: "group", open },
      h("summary", {}, t(`${title}（${list.length}）`, `${title} (${list.length})`)), note ? h("p", { className: "hint" }, note) : null, ...list.map(card))] : []);
    this.show(t("更新模型的变动", "What changed with the model"),
      ...(update ? [h("p", { className: "hint" }, t(`${when(update.at)} ${update.undone ? "换回了" : "换上了"}“${update.name}”。记忆的内容一点都没变，只是跟着模型换了位置。`, `${when(update.at)}: ${update.undone ? "went back to" : "switched to"} “${update.name}”. The memories themselves haven't changed. Only their places followed the model.`))] : []),
      ...(update?.start_changed ? [h("p", { className: "notice" }, t("你设的起点附近变化很大。如果一进来站的地方不对，走到合适的位置，再点一次“把这里设为起点”。", "A lot has changed around your starting point. If you start in the wrong spot, walk to a better one and click “Start from here” again."))] : []),
      ...(!waiting.length && !lost.length ? [h("p", {}, used.length ? (update?.undone ? t("每条记忆都回到原来的位置了。", "Every memory is back where it was.") : t("每条记忆都找到位置了。", "Every memory found its place.")) : t("这个源流里还没有记忆。", "There are no memories in this dwelling yet."))] : []),
      ...group(t("请你看一下", "Please review"), waiting, true, t("拿不准，所以先留在原来的位置，光点会淡一点。不急，以后再处理也可以。", "These are uncertain, so they stay where they were for now and their light is fainter. There is no hurry. You can do this later.")),
      ...group(t("没找到", "Not found"), lost, true, t("可能在新模型里删掉了。记忆还在原来的位置，照样能打开。", "Probably deleted in the new model. The memories stay where they were and can still be opened.")),
      ...group(t("已经对上，位置有变化", "Matched, with changes"), done.filter((p) => !still(p)), true),
      ...group(t("已经对上，位置没变", "Matched, not moved"), done.filter(still), false),
      ...(update?.back ? [h("button", { className: "danger", onclick: () => void this.switchBack() }, update.undone ? t(`再换回“${update.back_name}”`, `Switch to “${update.back_name}” again`) : t("撤销这次更新，换回上一版模型", "Undo this update and go back to the previous model"))] : []));
  }

  private async switchBack() {
    const { update } = this.data;
    if (!update?.back) return;
    const words = update.undone ? t(`换回“${update.back_name}”吗？之前确认过的位置都还记着。`, `Switch to “${update.back_name}”? The places you confirmed before are remembered.`)
      : t(`撤销这次更新，换回“${update.back_name}”吗？每条记忆回到更新前的位置。更新后新放的记忆也会留下，在上一版模型里找对应的位置。`, `Undo this update and go back to “${update.back_name}”? Every memory returns to where it was before the update. Memories you placed since then stay too, and are matched to the previous model.`);
    if (!(await ask(words, update.undone ? t("换回", "Switch") : t("撤销更新", "Undo update"), t("取消", "Cancel")))) return;
    try {
      await api.switchBack(this.id, update.back);
      sessionStorage.setItem(SHOW_UPDATE, this.id);
      location.reload();
    } catch (error) {
      toast(message(error));
    }
  }

  private goTo(place: Place) {
    this.world.visit(place);
    if (place.object && !this.world.sees(place)) this.world.look(place.object.node_index, place.position);
    this.world.showObject(place.object?.node_index ?? null);
    this.world.showRegion(place.kind === "point" ? place.position : null, place.radius);
  }

  /** 给一个位置选新地方：看候选，自己点一个，或留在原处。 */
  private settle(place: Place) {
    const { match } = place;
    const candidates = match?.candidates ?? [];
    const isPoint = place.kind === "point" && !place.object;
    const status = h("p", { className: "warning", role: "alert" });
    const follow = match?.status !== "chosen" && isPoint; // 空间里的点：候选的意思是“跟着它移动”
    const choose = (c: Candidate) => void this.resolve(place, { to: follow ? "point" : "object", node_index: c.node_index, position: c.position, view: c.view }, status);
    this.show(place.label, this.names(place),
      place.unsure && match ? h("p", {}, t("为什么要你看：", "Why this needs a look: "), match.reasons.join(t("；", "; ")), t("。", ".")) : "",
      ...(candidates.length ? [h("h3", {}, follow ? t("可以跟着旁边的东西一起移动", "It can move along with what was next to it") : t("可能是这些（场景里标成了橙色）", "It may be one of these (shown in orange in the scene)"))] : []),
      ...candidates.map((c) => h("article", {}, h("strong", {}, c.name),
        h("p", { className: "hint" }, c.reasons.join(t("，", ", ")), c.score != null ? t(`　匹配分数 ${c.score.toFixed(2)}`, ` · match score ${c.score.toFixed(2)}`) : ""),
        h("div", { className: "row" },
          h("button", { onclick: () => this.goTo({ ...place, kind: follow ? "point" : "object", position: c.position, view: c.view ?? undefined, object: this.data.objects.find((o) => o.node_index === c.node_index) }) }, t("走过去看", "Walk there and look")),
          h("button", { className: "main", onclick: () => choose(c) }, follow ? t("跟着它", "Follow it") : t("就是它", "This is it"))))),
      h("h3", {}, t("都不对？", "None of these?")),
      h("button", { onclick: () => this.choose(place) }, t("自己在场景里点一个位置", "Click a spot in the scene myself")),
      h("button", { onclick: () => void this.resolve(place, { to: "stay" }, status) }, t("留在原来的坐标，不跟着物体", "Keep the old coordinates, not tied to an object")),
      status,
      h("button", { className: "plain", onclick: () => void this.openUpdate() }, place.unsure ? t("以后再说", "Later") : t("返回", "Back")));
    this.world.showRegion(place.position, place.radius ?? 0);
    this.world.showObject(...candidates.map((c) => c.node_index));
  }

  private choose(place: Place) {
    this.world.showObject(null);
    this.show(place.label, this.names(place), h("p", {}, t("走到新的地方，点一下要放的物体或位置。", "Walk to the new spot and click the object or point where it belongs.")),
      h("button", { onclick: () => this.settle(place) }, t("返回", "Back")));
    this.choosing = place;
  }

  private chosen(place: Place, pick: Pick | null) {
    if (!pick) return;
    const object = this.data.objects.find((o) => o.node_index === pick.node_index)!;
    const status = h("p", { className: "warning", role: "alert" });
    const spot = { node_index: pick.node_index, position: pick.position, view: this.world.view };
    this.show(place.label, this.names(place), h("p", {}, t("选中了：", "Selected: "), h("strong", {}, object.name || t("没有名字的物体", "Unnamed object"))),
      h("button", { className: "main", onclick: () => void this.resolve(place, { to: "object", ...spot }, status) }, t("放在这个物体上", "Place on this object")),
      h("button", { onclick: () => void this.resolve(place, { to: "point", ...spot }, status) }, t("只放在这个点", "Place at this point only")),
      status, h("p", { className: "hint" }, t("不对的话，再点一下别的地方。", "Not right? Just click somewhere else.")), h("button", { onclick: () => this.settle(place) }, t("返回", "Back")));
    this.world.showRegion(pick.position, 0);
    this.world.showObject(pick.node_index);
    this.choosing = place;
  }

  private async resolve(place: Place, data: Omit<Parameters<typeof api.resolve>[2], "model_version">, status: HTMLElement) {
    try {
      const saved = await api.resolve(this.id, place.id, { ...data, model_version: this.data.dwelling.current_version });
      if (this.closed) return;
      this.data.places = this.data.places.map((p) => (p.id === saved.id ? saved : p));
      this.recall.reset();
      this.refreshMarkers();
      const left = this.unsure.length;
      toast(left ? t(`已保存。还有 ${left} 个位置要看。`, `Saved. ${num(left, "more place")} to review.`) : t("已保存。", "Saved."));
      await this.openUpdate();
    } catch (error) {
      status.textContent = message(error);
    }
  }

  private async openList() {
    if (!(await this.canLeave())) return;
    this.world.showObject(null);
    this.world.showRegion(null);
    const places = this.data.places.filter((p) => this.alive(p.id).length);
    const gone = this.data.memories.filter((m) => m.deleted_at);
    const off = this.data.memories.filter((m) => m.removed_at && !m.deleted_at);
    const line = (m: Placed) => h("div", { className: "memo" }, thumb(coverOf(m)),
      h("div", {}, h("strong", {}, nameOf(m)), h("small", {}, modeName(this.recallOf(m)))));
    const go = async (p: Place) => {
      this.world.visit(p);
      this.stage.classList.remove("blink");
      void this.stage.offsetWidth; // 让淡入的动画能重新播放
      this.stage.classList.add("blink");
      // 都会自己浮现的，就让它在场景里浮现；否则打开面板
      await (this.alive(p.id).every((m) => this.recallOf(m).mode === "near") ? this.close() : this.openPlace(p.id, true));
    };
    this.show(t("记忆列表", "Memories"),
      ...(this.data.missing ? [h("p", { className: "warning" }, t(`有 ${this.data.missing} 条记忆，在记忆库里找不到内容。位置都还记着；请看看“记忆库”文件夹有没有被挪动过。`, `The content of ${num(this.data.missing, "memory", "memories")} can't be found in the Memory Library. The places are remembered. Please check whether the “记忆库” folder was moved.`))] : []),
      ...(places.length ? [] : [h("p", {}, t("还没有记忆。点一下场景里的东西就可以添加。", "No memories yet. Click something in the scene to add one."))]),
      ...places.map((p) => h("article", {},
        h("p", { className: "hint" }, p.label),
        ...this.alive(p.id).map(line),
        h("div", { className: "row" },
          h("button", { onclick: () => void go(p) }, t("走过去", "Walk there")),
          h("button", { onclick: () => void this.openPlace(p.id, true) }, t("直接打开", "Open"))))),
      ...(off.length ? [h("h3", {}, t("从这里拿掉的（还在记忆库里）", "Removed from here (still in the Memory Library)")),
        ...off.map((m) => h("div", { className: "memo" }, h("div", {}, nameOf(m)), h("button", { onclick: () => void this.setRemoved(m, false) }, t("放回", "Put back"))))] : []),
      ...(gone.length ? [h("h3", {}, t("已删除（到期清空前可以找回）", "Deleted (can be restored until it is erased)")),
        ...gone.map((m) => h("div", { className: "memo" }, h("div", {}, nameOf(m)), h("button", { onclick: () => void this.restore(m) }, t("找回", "Restore"))))] : []));
  }
}
