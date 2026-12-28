// 总的记忆库：所有源流的记忆都在这里。可以先存进来，以后再放到源流里。
import { listOf, num, t, when } from "./i18n";
import { api, type Keep, type LibraryMemory } from "./api";
import { ask, h, message, toast } from "./dom";
import { backWithin, content, ContentFields, coverOf, daysLeft, daysWords, historyButton, matches, nameOf, placesOf, thumb, whereOf } from "./memory";

export class LibraryScreen {
  private memories: LibraryMemory[] = [];
  private grid = h("div", { className: "tiles" }, t("正在读取……", "Loading…"));
  private gone = h("details", { className: "gone", hidden: true });
  private keep: Keep = { days: null, dwelling_days: null, choices: [], held: null };
  private keepBox = h("div", { className: "keep" });
  private notice = h("p", { className: "warning", role: "alert", hidden: true });
  private search = h("input", { type: "text", placeholder: t("找一找：标题、文字、文件名、源流", "Search titles, text, file names, dwellings"), ariaLabel: t("找记忆", "Search memories") });
  private loose = h("input", { type: "checkbox" });
  private dialog: HTMLDialogElement | null = null;
  private dirty = false;

  constructor(private app: HTMLElement) {
    this.search.oninput = this.loose.onchange = () => this.draw();
    const page = h("main", { className: "library" },
      h("header", {}, h("a", { className: "button", href: "#/", title: t("返回首页", "Back to the home page"), ariaLabel: t("返回首页", "Back to the home page") }, "←"), h("h1", {}, t("记忆库", "Memory Library")),
        h("button", { onclick: () => void api.showLibrary().catch((error) => toast(message(error))) }, t("打开文件夹", "Open folder")),
        h("button", { className: "main", onclick: () => this.write(null) }, t("＋ 添加记忆", "+ Add a memory"))),
      h("div", { className: "row find" }, this.search, h("label", { className: "check" }, this.loose, t("只看还没放进源流的", "Only those not in any dwelling yet"))),
      this.notice, this.grid, this.gone, this.keepBox);
    // 文件拖到页面上，就直接开始添加
    page.ondragover = (e) => { if (e.dataTransfer?.types.includes("Files")) e.preventDefault(); };
    page.ondrop = (e) => {
      if (!e.dataTransfer?.files.length) return;
      e.preventDefault();
      this.write(null, [...e.dataTransfer.files]);
    };
    app.replaceChildren(page);
  }

  async open() {
    document.title = t("记忆库", "Memory Library");
    await this.refresh();
  }

  dispose() {
    this.dirty = false;
    this.dialog?.close();
  }

  get hasUnsaved() {
    return this.dirty;
  }

  async canLeave() {
    if (this.dirty && !(await ask(t("这条记忆还没有保存。", "This memory hasn't been saved yet."), t("不保存，离开", "Leave without saving"), t("继续写", "Keep writing")))) return false;
    this.dirty = false;
    return true;
  }

  private async refresh() {
    const { memories, broken, keep } = await api.memories();
    this.memories = memories;
    this.keep = keep;
    this.notice.hidden = !broken.length;
    this.notice.textContent = t(`有源流读不出来：${listOf(broken)}。它用了哪些记忆，这里暂时看不到。`, `Some dwellings can't be read: ${listOf(broken)}. For now, the memories they use can't be shown here.`);
    this.draw();
  }

  private draw() {
    const alive = this.memories.filter((m) => !m.deleted_at).reverse();
    const found = alive.filter((m) => matches(m, this.search.value.trim()) && !(this.loose.checked && m.uses.length));
    this.grid.replaceChildren(...(found.length ? found.map((m) => this.tile(m)) : [
      h("p", { className: "hint" }, alive.length ? t("没有找到。", "Nothing found.") : t("还没有记忆。点“添加记忆”，或把照片、声音、视频拖到这里。", "No memories yet. Click “Add a memory”, or drop photos, sound or video here."))]));
    const gone = this.memories.filter((m) => m.deleted_at);
    this.gone.hidden = !gone.length;
    this.gone.replaceChildren(h("summary", {}, t(`已删除 ${gone.length} 条，可以找回`, `${num(gone.length, "deleted memory", "deleted memories")}, can be restored`)), ...gone.map((m) => h("div", { className: "memo" },
      thumb(coverOf(m)), h("div", {}, nameOf(m), h("small", {}, whereOf(m)), h("small", {}, daysLeft(m.clears_at))), h("button", { onclick: () => void this.setDeleted(m, false) }, t("找回", "Restore")))));
    this.drawKeep();
  }

  /** 删除的记忆和源流各保留多久。 */
  private drawKeep() {
    const { days, dwelling_days, choices, held } = this.keep;
    const select = (value: number | null, name: string, save: (days: number) => void) => {
      const box = h("select", { ariaLabel: name }, ...(value ? [] : [h("option", { value: "" }, t("请选择", "Please choose"))]),
        ...choices.map((d) => h("option", { value: String(d), selected: d === value }, daysWords(d))));
      box.onchange = () => { if (box.value) save(Number(box.value)); };
      return box;
    };
    const button = (words: string, run: () => void) => h("button", { type: "button", onclick: run }, words);
    const problem = held === "clock" ? h("p", { className: "warning" }, t("电脑现在的时间，比上次打开时还早，所以先不清空任何东西。请检查电脑的时间。如果现在的时间是对的，", "Your computer's clock is earlier than the last time you opened this, so nothing will be erased for now. Please check the clock. If the time is right, "),
      button(t("从现在重新算", "start counting from now"), () => void this.setKeep(days!, dwelling_days!)))
      : held ? h("p", { className: "warning" }, t("保留时间的设置读不出来，所以先不清空任何东西。请重新选一次。", "The setting for how long to keep things can't be read, so nothing will be erased for now. Please choose again.")) : null;
    // 只提醒，不替用户改
    const short = days && dwelling_days && days < dwelling_days ? h("p", { className: "warning" },
      t(`记忆的保留时长应该大于或等于源流。现在找回源流时，一起删掉的记忆可能已经清空了。`, `Memories should be kept at least as long as dwellings. As it is, if you restore a dwelling, the memories deleted with it may already be gone.`),
      button(t(`把记忆也改成 ${daysWords(dwelling_days)}`, `Keep memories for ${daysWords(dwelling_days)} too`), () => void this.setKeep(dwelling_days, dwelling_days))) : null;
    this.keepBox.replaceChildren(h("p", {}, t("删除后保留多久，到期真正清空，找不回来：", "How long to keep deleted things before they are erased for good:")),
      h("div", { className: "row" }, h("label", {}, t("记忆 ", "Memories "), select(days, t("删除的记忆保留多久", "How long to keep deleted memories"), (d) => void this.setKeep(d, dwelling_days ?? d))),
        h("label", {}, t("源流 ", "Dwellings "), select(dwelling_days, t("删除的源流保留多久", "How long to keep deleted dwellings"), (d) => void this.setKeep(days ?? d, d)))),
      ...[problem, short].filter((x) => x !== null));
  }

  private async setKeep(days: number, dwellingDays: number) {
    try {
      const { needs, dwellings } = await api.setKeep(days, dwellingDays);
      if (needs.length || dwellings.length) {
        const names = new Map((dwellings.length ? await api.list() : []).map((d) => [d.id, d.name]));
        const lines = [...dwellings.map((id) => h("li", {}, t(`源流“${names.get(id) ?? id}”`, `Dwelling “${names.get(id) ?? id}”`))),
          ...needs.map((id) => this.memories.find((m) => m.id === id)).map((m) => h("li", {}, m ? nameOf(m) : t("刚刚删除的一条", "One that was just deleted")))];
        const what = [dwellings.length ? t(`${dwellings.length} 个源流`, `${num(dwellings.length, "dwelling")}`) : "", needs.length ? t(`${needs.length} 条记忆`, `${num(needs.length, "memory", "memories")}`) : ""].filter(Boolean).join(t("和 ", " and "));
        if (!(await ask([h("p", {}, t(`照新的时长，这 ${what}已经过期，会马上清空，再也找不回来：`, `With the new setting, ${what} would already be out of time and erased right away, with no way back:`)),
          h("div", { className: "uses" }, h("ul", {}, ...lines))], t(`清空这 ${what}`, `Erase ${what}`), t("取消", "Cancel")))) return this.drawKeep();
        const again = await api.setKeep(days, dwellingDays, needs, dwellings);
        if (again.needs.length || again.dwellings.length) throw new Error(t("刚刚有变化，这次什么都没有改。请再选一次。", "Something just changed, so nothing was done this time. Please choose again."));
      }
      toast(t(`已保存：删除的记忆保留 ${daysWords(days)}，源流保留 ${daysWords(dwellingDays)}。`, `Saved: deleted memories are kept for ${daysWords(days)}, dwellings for ${daysWords(dwellingDays)}.`));
    } catch (error) {
      toast(message(error));
    }
    await this.refresh().catch((error) => toast(message(error)));
  }

  private tile(m: LibraryMemory) {
    const cover = coverOf(m);
    return h("button", { className: "tile", onclick: () => this.look(m) },
      cover?.kind === "image" ? thumb(cover) : h("span", { className: "thumb words", ariaHidden: "true" }, m.text.slice(0, 60) || thumb(cover).textContent!),
      h("strong", {}, nameOf(m)), h("small", {}, whereOf(m)));
  }

  /** 弹窗。有没保存的内容时，按 Esc 或点关闭都会先问。 */
  private show(title: string, ...children: (Node | string | null)[]) {
    this.dialog?.close();
    const close = async () => { if (await this.canLeave()) dialog.close(); };
    const dialog: HTMLDialogElement = h("dialog", { className: "wide", onclose: () => { dialog.remove(); if (this.dialog === dialog) this.dialog = null; } },
      h("div", { className: "row head" }, h("h2", {}, title), h("button", { className: "close", type: "button", onclick: () => void close(), title: t("关闭", "Close"), ariaLabel: t("关闭", "Close") }, "✕")),
      ...children);
    dialog.addEventListener("cancel", (e) => { if (e.target === dialog) { e.preventDefault(); void close(); } });
    // 浏览器连按两次 Esc 会硬关，这里先接住
    dialog.addEventListener("keydown", (e) => { if (e.key === "Escape") { e.preventDefault(); void close(); } });
    this.app.append(dialog);
    dialog.showModal();
    this.dialog = dialog;
    return { dialog, close };
  }

  private look(m: LibraryMemory) {
    const { count, list } = placesOf(m.uses, true);
    this.show(m.title ? t("记忆", "Memories") : nameOf(m), content(m),
      h("p", { className: "hint" }, when(m.created_at), t("　", " · "),
        historyButton(m, async () => { this.dialog?.close(); await this.refresh(); const now = this.memories.find((x) => x.id === m.id); if (now) this.look(now); })),
      m.uses.length ? h("div", {}, t("放在 ", "In "), count, m.uses.length === 1 ? t(" 个位置", " place") : t(" 个位置", " places"), list)
        : h("p", { className: "hint" }, t("还没放进源流。走进一个源流，点一下场景里的东西，再选“从记忆库选”。", "Not in any dwelling yet. Walk into a dwelling, click something in the scene, then choose “From the Memory Library”.")),
      h("div", { className: "row" }, h("button", { onclick: () => this.write(m) }, t("修改", "Edit")),
        h("button", { className: "danger", onclick: () => void this.remove(m) }, t("从记忆库删除", "Delete from the library"))));
  }

  private write(memory: LibraryMemory | null, files: File[] = []) {
    const save = h("button", { className: "main", type: "submit" }, t("保存", "Save"));
    const status = h("p", { className: "warning", role: "alert" });
    const apart = h("input", { type: "checkbox" });
    const apartBox = h("label", { className: "check", hidden: true }, apart, h("span", {}, t("每个文件单独存成一条", "Save each file as its own memory"), h("small", {}, t("写了标题和文字的话，每一条都会带上", "If you wrote a title or text, every one of them gets it"))));
    const fields = new ContentFields(memory, () => { this.dirty = true; drawApart(); });
    const drawApart = () => { apartBox.hidden = !!memory || fields.added.length < 2; };
    const shared = memory?.uses.length ? h("p", { className: "hint" }, t(`放在：${whereOf(memory)}。改了内容，那里也会一起变。`, `Placed in: ${whereOf(memory)}. If you change the content, it changes there too.`)) : null;
    const form = h("form", {}, shared, fields.element, apartBox, status,
      h("div", { className: "row" }, h("button", { type: "button", onclick: () => void close() }, t("取消", "Cancel")), save));
    form.onsubmit = async (event: SubmitEvent) => {
      event.preventDefault();
      if (save.disabled) return;
      save.disabled = true;
      status.textContent = t("正在保存……", "Saving…");
      try {
        let count = 1;
        if (memory) {
          await api.edit(memory.id, { ...fields.data, updated_at: memory.updated_at }, fields.added);
        } else if (!apartBox.hidden && apart.checked) {
          // 一个一个存，存好的就从表单里去掉；中途出错，再按保存会接着存剩下的
          for (count = 0; fields.added.length; count++) {
            await api.newMemory(fields.data, [fields.added[0]]);
            fields.dropFirst();
          }
        } else {
          await api.newMemory(fields.data, fields.added);
        }
        this.dirty = false;
        dialog.close();
        toast(count > 1 ? t(`已存进记忆库，一共 ${count} 条。`, `Saved ${num(count, "memory", "memories")} to the library.`) : t("已保存。", "Saved."));
        await this.refresh();
      } catch (error) {
        status.textContent = message(error); // 表单原样留着，写的内容不会丢
        save.disabled = false;
        void this.refresh().catch(() => {});
      }
    };
    const { dialog, close } = this.show(memory ? t("修改记忆", "Edit memory") : t("添加记忆", "Add a memory"), form);
    fields.acceptDrop(dialog);
    if (files.length) fields.add(files);
    fields.title.focus();
  }

  private async remove(m: LibraryMemory) {
    const { count, list } = placesOf(m.uses);
    const where = m.uses.length ? [h("p", {}, t("它放在 ", "It is in "), count, t(" 个位置，都会一起消失。", m.uses.length === 1 ? " place, and will disappear from there. " : " places, and will disappear from all of them. ")), list] : [];
    if (!(await ask([h("p", {}, t(`从记忆库删除“${nameOf(m)}”吗？`, `Delete “${nameOf(m)}” from the library?`)), ...where, h("p", {}, t(`${backWithin(this.keep)}在记忆库最下面找回，会回到原来的位置。${this.keep.days ? "过期就真正清空，找不回来了。" : ""}`, `${backWithin(this.keep)} restore it at the bottom of the Memory Library, and it goes back to where it was.${this.keep.days ? " After that it is erased for good." : ""}`))], t("删除", "Delete"), t("取消", "Cancel")))) return;
    await this.setDeleted(m, true);
  }

  private async setDeleted(m: LibraryMemory, deleted: boolean) {
    try {
      const now = await api.setDeleted(m, deleted);
      this.dialog?.close();
      await this.refresh();
      if (deleted) toast(t(`已删除“${nameOf(m)}”。`, `“${nameOf(m)}” deleted.`), { label: t("撤销", "Undo"), run: () => void this.setDeleted({ ...m, ...now }, false) });
      else toast(t(`已找回“${nameOf(m)}”。`, `“${nameOf(m)}” restored.`));
    } catch (error) {
      toast(message(error));
    }
  }
}
