// 记忆的内容：显示、小图、填写的表单、从记忆库里挑一条。记忆库页面和源流里都用这些。
import { listOf, num, t, when } from "./i18n";
import { api, type Keep, type LibraryMemory, type MediaFile, type Memory } from "./api";
import { h, message, richText, showPhoto, toast } from "./dom";

const ACCEPT = ".jpg,.jpeg,.png,.gif,.webp,.bmp,.avif,.mp3,.wav,.m4a,.ogg,.oga,.opus,.flac,.aac,.mp4,.webm,.mov,.m4v,.txt,.md";

export const nameOf = (m: Memory) => m.title || m.text.slice(0, 20) || m.files[0]?.original_name || t("没有标题", "Untitled");

/** “2 个位置”里的蓝色数字，点一下在 list 里按源流列出具体是哪些，再点收起。links 为 true 时源流名字可以点过去。 */
export function placesOf(uses: LibraryMemory["uses"], links = false) {
  const groups = new Map<string, LibraryMemory["uses"]>();
  for (const u of uses) groups.set(u.dwelling, [...(groups.get(u.dwelling) ?? []), u]);
  const list = h("div", { className: "uses", hidden: true }, ...[...groups.values()].map((group) => h("div", {},
    links && !group[0].deleted ? h("a", { href: "#/" + encodeURIComponent(group[0].dwelling) }, group[0].name) : h("strong", {}, group[0].name + (group[0].deleted ? t("（已删除的源流）", " (deleted dwelling)") : "")),
    h("ul", {}, ...group.map((u) => h("li", {}, u.label || t("没有名字的位置", "Unnamed place")))))));
  const count = h("button", { type: "button", className: "count", title: t("看看是哪些地方", "See where"), ariaLabel: t(`${uses.length}，看看是哪些地方`, `${uses.length}, see where`), ariaExpanded: "false" }, String(uses.length));
  count.onclick = () => {
    list.hidden = !list.hidden;
    count.ariaExpanded = String(!list.hidden);
    count.title = list.hidden ? t("看看是哪些地方", "See where") : t("收起", "Close");
  };
  return { count, list };
}

/** 天数的叫法。 */
export const daysWords = (days: number) => ({ 7: t("1 周", "1 week"), 14: t("2 周", "2 weeks"), 30: t("1 个月", "1 month") })[days] ?? t(`${days} 天`, `${num(days, "day")}`);

/** 还剩几天清空。 */
export function daysLeft(clearsAt: string | null) {
  if (!clearsAt) return t("暂时不会清空", "Won't be erased for now");
  const days = Math.ceil((Date.parse(clearsAt) - Date.now()) / 86400000);
  return days > 1 ? t(`还剩 ${days} 天，之后清空`, `${num(days, "day")} left, then erased for good`) : t("不到 1 天就清空", "Will be erased in less than a day");
}

/** 删除前的说明：多久以内可以找回。 */
export const backWithin = (keep: Keep) => (keep.days ? t(`${daysWords(keep.days)}内可以`, `Within ${daysWords(keep.days)}, you can`) : t("以后可以", "Later, you can"));

/** 放在哪些源流里，写成一行字。 */
export function whereOf(m: LibraryMemory): string {
  const names = new Set(m.uses.map((u) => u.name + (u.deleted ? t("（已删除）", " (deleted)") : "")));
  return names.size ? listOf([...names]) : t("还没放进源流", "Not in any dwelling yet");
}

export function content(memory: Pick<Memory, "title" | "text" | "files">): HTMLElement {
  return h("div", {},
    memory.title ? h("h3", {}, memory.title) : null,
    memory.text ? richText(memory.text) : null,
    ...memory.files.map(media));
}

/** 小图。不是图片就用一个字代替。 */
export function thumb(file?: MediaFile): HTMLElement {
  if (file?.kind === "image") return h("img", { className: "thumb", src: api.mediaUrl(file.id), alt: "", loading: "lazy" });
  return h("span", { className: "thumb", ariaHidden: "true" }, file?.kind === "audio" ? "♪" : file?.kind === "video" ? "▶" : t("文", "T"));
}

export const coverOf = (m: Memory) => m.files.find((f) => f.kind === "image") ?? m.files[0];

function media(file: MediaFile): HTMLElement {
  const src = api.mediaUrl(file.id);
  const box = h("figure");
  const failed = () => box.replaceChildren(
    h("p", { className: "warning" }, t(`“${file.original_name}”在浏览器里打不开。原文件还在，没有丢。`, `Your browser can't open “${file.original_name}”. The original file is still here. Nothing is lost.`)),
    h("a", { href: api.mediaUrl(file.id, true) }, t("把文件另存出来", "Save a copy of the file")));
  if (file.kind === "image") {
    box.append(h("button", { className: "zoom", type: "button", title: t("放大看", "Enlarge"), onclick: () => showPhoto(src, file.original_name) },
      h("img", { src, alt: file.original_name, onerror: failed })));
  } else if (file.kind === "audio") {
    box.append(h("audio", { src, controls: true, preload: "metadata", onerror: failed }));
  } else if (file.kind === "video") {
    box.append(h("video", { src, controls: true, preload: "metadata", playsInline: true, onerror: failed }));
  } else {
    const text = h("div", { className: "text" }, t("正在读取……", "Loading…"));
    box.append(text);
    fetch(src).then((r) => (r.ok ? r.text() : Promise.reject())).then((t) => text.replaceWith(richText(t)), failed);
  }
  box.append(h("figcaption", {}, file.original_name));
  return box;
}

/** 标题、文字、文件这几栏。changed 在每次改动时叫一声。 */
export class ContentFields {
  readonly title = h("input", { type: "text", maxLength: 200 });
  private text = h("textarea", { rows: 7 });
  private input = h("input", { type: "file", multiple: true, accept: ACCEPT });
  private list = h("ul", { className: "files" });
  private drop = h("label", { className: "drop" }, t("＋ 图片、声音、视频", "+ Images, sound, video"), h("small", {}, t("点这里选，或把文件拖进来", "Click to choose, or drop files here")), this.input);
  private kept: MediaFile[];
  added: File[] = [];
  readonly element = h("div", {},
    h("label", {}, t("标题", "Title"), this.title), h("label", {}, t("文字", "Text"), this.text),
    h("p", { className: "hint" }, t("公式写在两个 $ 中间，例如 $E=mc^2$", "Put formulas between two $ signs, for example $E=mc^2$")),
    this.drop, this.list);

  constructor(memory: Memory | null, private changed: () => void) {
    this.title.value = memory?.title ?? "";
    this.text.value = memory?.text ?? "";
    this.kept = [...(memory?.files ?? [])];
    this.title.oninput = this.text.oninput = changed;
    this.input.onchange = () => { const files = [...this.input.files!]; this.input.value = ""; this.add(files); };
    this.draw();
  }

  add(files: Iterable<File>) {
    this.added.push(...files);
    this.redraw();
  }

  /** 第一个新文件已经单独存好了，从表单里去掉。 */
  dropFirst() {
    this.added = this.added.slice(1);
    this.draw();
  }

  /** 文件拖到 area 的哪里都算。 */
  acceptDrop(area: HTMLElement) {
    area.ondragover = (e) => { if (e.dataTransfer?.types.includes("Files")) { e.preventDefault(); this.drop.classList.add("over"); } };
    area.ondragleave = () => this.drop.classList.remove("over");
    area.ondrop = (e) => {
      this.drop.classList.remove("over");
      if (!e.dataTransfer?.files.length) return;
      e.preventDefault();
      e.stopPropagation();
      this.add(e.dataTransfer.files);
    };
  }

  get data() {
    return { title: this.title.value, text: this.text.value, keep_files: this.kept.map((f) => f.id) };
  }

  get empty() {
    return !(this.title.value.trim() || this.text.value.trim() || this.kept.length || this.added.length);
  }

  private redraw() {
    this.draw();
    this.changed();
  }

  private draw() {
    const row = (icon: HTMLElement, name: string, remove: () => void) => h("li", {}, icon, h("span", { title: name }, name),
      h("button", { type: "button", onclick: () => { remove(); this.redraw(); } }, t("拿掉", "Remove")));
    this.list.replaceChildren(
      ...this.kept.map((f) => row(thumb(f), f.original_name, () => { this.kept = this.kept.filter((k) => k !== f); })),
      ...this.added.map((f) => row(h("span", { className: "thumb" }, t("新", "New")), f.name, () => { this.added = this.added.filter((k) => k !== f); })));
  }
}

/** 按输入的字找记忆：标题、文字、文件名、所在的源流都找。 */
export function matches(m: LibraryMemory, words: string): boolean {
  const all = [m.title, m.text, ...m.files.map((f) => f.original_name), whereOf(m)].join("\n").toLowerCase();
  return words.toLowerCase().split(/\s+/).every((word) => all.includes(word));
}

/** 从记忆库里挑一条。except 里的不列出来。 */
export function picker(except: Set<string>, picked: (memory: LibraryMemory) => void): HTMLElement {
  const search = h("input", { type: "text", placeholder: t("找一找", "Search"), ariaLabel: t("在记忆库里找", "Search the Memory Library") });
  const list = h("div", { className: "pick" }, t("正在读取……", "Loading…"));
  let all: LibraryMemory[] = [];
  let chosen = "";
  const draw = () => {
    const found = all.filter((m) => matches(m, search.value.trim()));
    list.replaceChildren(...(found.length ? found.map((m) => {
      const radio = h("input", { type: "radio", name: "pick", checked: m.id === chosen });
      radio.onchange = () => { chosen = m.id; picked(m); };
      return h("label", { className: "memo" }, radio, thumb(coverOf(m)), h("div", {}, h("strong", {}, nameOf(m)), h("small", {}, whereOf(m))));
    }) : [h("p", { className: "hint" }, all.length ? t("没有找到。", "Nothing found.") : t("记忆库里没有可以放的记忆。", "There are no memories in the library to place here."))]));
  };
  search.oninput = draw;
  search.onkeydown = (e) => { if (e.key === "Enter") e.preventDefault(); }; // 回车是找，不是保存
  api.memories().then(({ memories }) => {
    // 新的在前；还没放进源流的排最前面
    all = memories.filter((m) => !m.deleted_at && !except.has(m.id)).reverse().sort((a, b) => Number(!!a.uses.length) - Number(!!b.uses.length));
    draw();
  }, (error) => list.replaceChildren(h("p", { className: "warning" }, message(error))));
  return h("div", {}, search, list);
}

/** “历史”按钮：看最近几次改动前的样子，可以恢复其中一版。恢复后把新的内容交给 done。 */
export function historyButton(memory: Memory, done: (memory: Memory) => Promise<unknown>): HTMLElement {
  const open = async () => {
    let versions;
    try {
      versions = await api.history(memory.id);
    } catch (error) {
      return toast(message(error));
    }
    const status = h("p", { className: "warning", role: "alert" });
    const dialog: HTMLDialogElement = h("dialog", { className: "wide", onclose: () => dialog.remove() },
      h("div", { className: "row head" }, h("h2", {}, t("历史", "History")), h("button", { className: "close", type: "button", onclick: () => dialog.close(), title: t("关闭", "Close"), ariaLabel: t("关闭", "Close") }, "✕")),
      h("p", { className: "hint" }, versions.length ? t("最近 5 次改动前的样子，最近的在上面。恢复以后，现在的内容也会留在历史里。", "How this memory looked before each of its last 5 changes, newest first. If you restore one, the current version is kept in the history too.") : t("这条记忆还没有改动过。以后每次修改，改动前的样子会留在这里，最多 5 次。", "This memory hasn't been changed yet. Each time you edit it, the version before the change is kept here, up to 5.")),
      status,
      ...versions.map((v) => {
        const restore = h("button", { type: "button", onclick: async () => {
          restore.disabled = true;
          try {
            const now = await api.restoreVersion(memory, v.id);
            dialog.close();
            await done(now);
            toast(t("已恢复到这一版。", "This version is restored."));
          } catch (error) {
            status.textContent = message(error);
            restore.disabled = false;
          }
        } }, t("恢复到这一版", "Restore this version"));
        return h("article", {}, h("p", { className: "hint" }, t(`${when(v.at)} 改动之前`, `Before the change on ${when(v.at)}`)), content(v), h("div", { className: "row" }, restore));
      }));
    document.body.append(dialog);
    dialog.showModal();
  };
  return h("button", { type: "button", className: "plain past", onclick: () => void open() }, memory.versions ? t(`历史（${memory.versions}）`, `History (${memory.versions})`) : t("历史", "History"));
}
