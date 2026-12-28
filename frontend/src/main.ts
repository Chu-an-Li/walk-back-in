import { chinese, listOf, num, switchLanguage, t, when } from "./i18n";
import "./style.css";
import { api, type DwellingItem, type LibraryMemory, type Summary } from "./api";
import { edit, h, logo, message, toast } from "./dom";
import { DwellingScreen, SHOW_UPDATE } from "./dwelling";
import { LibraryScreen } from "./library";
import { coverOf, daysLeft, daysWords, nameOf, thumb } from "./memory";

const LIBRARY = "#library"; // 源流的地址是 #/名字，不会和它重复
const WAVES = `<svg viewBox="0 0 48 48" fill="none" stroke="#c9973f" stroke-width="3" stroke-linecap="round"><path d="M6 20q6-6 12 0t12 0 12 0"/><path d="M6 29q6-6 12 0t12 0 12 0"/><path d="M12 38q6-6 12 0t12 0"/><circle cx="24" cy="9" r="3.4" fill="#f0bf5c" stroke="none"/></svg>`;

const app = document.querySelector<HTMLDivElement>("#app")!;
let screen: DwellingScreen | LibraryScreen | null = null;

function summaryLines(s: Summary): HTMLElement {
  const [x, y, z] = s.size.map((v) => v.toFixed(1));
  return h("div", { className: "summary" },
    h("p", {}, t(`${s.object_count} 个独立物体，其中 ${s.with_id} 个有 ID；${s.triangles.toLocaleString()} 个三角面；文件 ${(s.file_size / 1048576).toFixed(1)} MB。`, `${num(s.object_count, "separate object")}, ${s.with_id.toLocaleString("en")} with an ID; ${num(s.triangles, "triangle")}; file size ${(s.file_size / 1048576).toFixed(1)} MB.`)),
    h("p", {}, t(`长 ${x} 米，宽 ${z} 米，高 ${y} 米。如果和真实大小差很多，请检查导出单位。`, `${x} m long, ${z} m wide, ${y} m high. If this is far from the real size, check the export units.`)),
    ...s.warnings.map((w) => h("p", { className: "warning" }, w)));
}

function newDwelling(): HTMLDetailsElement {
  const name = h("input", { type: "text", maxLength: 60, required: true, placeholder: t("比如：我的小学", "For example: My primary school") });
  const file = h("input", { type: "file", accept: ".glb", required: true });
  const button = h("button", { className: "main", type: "submit" }, t("建成源流", "Create dwelling"));
  const status = h("div", { role: "status" });
  const form = h("form", {},
    h("label", {}, t("名字", "Name"), name),
    h("label", {}, t("3D 模型（.glb）", "3D model (.glb)"), file),
    button, status);
  form.onsubmit = async (event) => {
    event.preventDefault();
    button.disabled = true;
    status.replaceChildren(t("正在复制和检查模型……", "Copying and checking the model…"));
    try {
      const made = await api.create(name.value, file.files![0]);
      status.replaceChildren(h("h3", {}, t("模型检查结果", "Model check")), summaryLines(made.summary),
        h("a", { className: "button main", href: "#/" + encodeURIComponent(made.id) }, t("走进去", "Walk in")));
      form.reset();
    } catch (error) {
      status.replaceChildren(h("p", { className: "warning" }, message(error)));
    }
    button.disabled = false;
  };
  return h("details", {}, h("summary", {}, t("＋ 新建源流", "+ New dwelling")), form);
}

/** 首页背景：小星星和小光球沿着漩涡汇进主图标。
 *  动画全写在 style.css 里，由浏览器自己播放，这里只摆一次位置，不逐帧计算。 */
function sky(): HTMLElement {
  const box = h("div", { className: "sky", ariaHidden: "true" });
  for (let i = 0; i < 60; i++) {
    const dot = h("i", { className: i % 3 ? "" : "star" });
    const time = 16 + Math.random() * 14;
    // 角度按黄金角错开，四周分布均匀；负的延迟让它们一打开就已经在路上
    const set = { a: `${i * 137.5}deg`, r: `${45 + Math.random() * 35}vmax`, s: `${dot.className ? 9 + Math.random() * 7 : 5 + Math.random() * 6}px`, t: `${time}s`, d: `${-Math.random() * time}s` };
    for (const [key, value] of Object.entries(set)) dot.style.setProperty("--" + key, value);
    box.append(dot);
  }
  return box;
}

// 切到别的窗口时，首页的动画停住，不占电脑；回来接着动
const still = () => document.body.classList.toggle("still", !document.hasFocus());
addEventListener("blur", still);
addEventListener("focus", still);

/** 卡片右边的“⋯”菜单。 */
function menu(item: DwellingItem): HTMLElement {
  const run = (label: string, action: () => void, className = "") =>
    h("button", { className, onclick: () => { box.open = false; action(); } }, label);
  const list = h("div", { className: "menu" },
    item.error ? null : run(t("重命名", "Rename"), () => edit(t("重命名", "Rename"), item.name, async (name) => { await api.rename(item.id, name); await refresh(); })),
    item.error ? null : run(t("更新模型", "Update model"), () => updateModel(item)),
    run(t("打开文件夹", "Open folder"), () => void api.showFolder(item.id).catch((error) => toast(message(error)))),
    item.error ? null : run(t("删除", "Delete"), () => void remove(item), "danger"));
  const box = h("details", { className: "more", name: "more" }, h("summary", { title: t("更多", "More"), ariaLabel: t(`“${item.name}”的更多操作`, `More actions for “${item.name}”`) }, "⋯"), list);
  return box;
}

/** 换上新版模型。换好后走进源流，先列出变动。 */
function updateModel(item: DwellingItem) {
  const { update } = item;
  const file = h("input", { type: "file", accept: ".glb", required: true, ariaLabel: t("新版模型", "New model") });
  const button = h("button", { className: "main", type: "submit" }, t("更新", "Update"));
  const status = h("p", { role: "status" });
  const see = () => {
    sessionStorage.setItem(SHOW_UPDATE, item.id);
    dialog.close();
    location.hash = "#/" + encodeURIComponent(item.id);
  };
  const dialog: HTMLDialogElement = h("dialog", { onclose: () => dialog.remove() },
    h("form", {
      onsubmit: async (event: SubmitEvent) => {
        event.preventDefault();
        if (button.disabled) return;
        button.disabled = true;
        status.className = "";
        status.textContent = t("正在检查模型，给每条记忆找新的位置……", "Checking the model and finding the new place of each memory…");
        try {
          await api.updateModel(item.id, file.files![0]);
          if (dialog.open) see();
          else await refresh();
        } catch (error) {
          status.className = "warning";
          status.textContent = message(error);
          button.disabled = false;
        }
      },
    }, h("h3", {}, t(`更新“${item.name}”的模型`, `Update the model of “${item.name}”`)),
      h("p", {}, t("选改好的新版 .glb。记忆的内容不会变，位置会自动跟着模型走；拿不准的先留在原处，等你确认。", "Choose the new version of your .glb. The memories themselves won't change, and their places follow the model. Anything uncertain stays where it was until you confirm it.")),
      file, h("p", { className: "hint" }, t("现在这一版会留着，不满意可以整个撤销。更早的一版会删掉。", "The current model is kept, so you can undo the whole update. The one before it will be deleted.")), status,
      h("div", { className: "row" }, h("button", { type: "button", onclick: () => dialog.close() }, t("取消", "Cancel")), button)),
    update ? h("p", { className: "hint" }, t(`上次：${when(update.at)}　`, `Last update: ${when(update.at)} · `), h("button", { className: "plain past", onclick: see }, t("查看变动，或撤销", "See the changes, or undo"))) : null);
  document.body.append(dialog);
  dialog.showModal();
}

/** 删除源流。里面有只属于它的记忆时，请用户选：一起删除（默认）、全部保留，还是保留一部分。 */
async function remove(item: DwellingItem) {
  let own: LibraryMemory[] = [];
  let after = "", memoriesAfter = "";
  try {
    const { memories, keep } = await api.memories();
    const within = (days: number | null) => (days ? t(`${daysWords(days)}内可以找回，过期就真正清空`, `can be restored for ${daysWords(days)}, then erased for good`) : t("以后可以找回", "can be restored later"));
    after = t(`在首页最下面，源流 ${within(keep.dwelling_days)}。`, `At the bottom of the home page, the dwelling ${within(keep.dwelling_days)}. `);
    memoriesAfter = keep.days === keep.dwelling_days ? t("一起删掉的记忆也一样。", "The same goes for the memories deleted with it. ") : t(`一起删掉的记忆 ${within(keep.days)}。`, `The memories deleted with it ${within(keep.days)}. `);
    own = memories.filter((m) => !m.deleted_at && m.uses.length && m.uses.every((u) => u.dwelling === item.id));
  } catch (error) {
    toast(message(error));
    return;
  }
  const others = item.memory_count! - own.length;
  let mode: "keep" | "some" | "none" = "none";
  const boxes = own.map(() => h("input", { type: "checkbox", checked: true })); // 打勾的留下；一开始全打勾
  const going = () => own.filter((_, i) => mode === "none" || (mode === "some" && !boxes[i].checked)).map((m) => m.id);

  const all = h("button", { type: "button", className: "plain" });
  const list = h("div", { hidden: true }, h("div", { className: "row pickhead" }, h("span", {}, t("打勾的留下，没打勾的删除", "Ticked ones stay. The others are deleted")), all),
    h("div", { className: "pick" }, ...own.map((m, i) => h("label", { className: "memo" }, boxes[i], thumb(coverOf(m)),
      h("div", {}, h("strong", {}, nameOf(m)), h("small", {}, listOf(m.uses.map((u) => u.label))))))));
  const yes = h("button", { className: "danger" });
  const draw = () => {
    const gone = going().length;
    list.hidden = mode !== "some";
    all.textContent = boxes.every((b) => b.checked) ? t("全不选", "Untick all") : t("全选", "Tick all");
    yes.textContent = !own.length ? t("删除", "Delete") : !gone ? t("去除源流，不删记忆", "Remove the dwelling, keep all memories") : gone === own.length ? t(`删除源流和 ${gone} 条记忆`, `Delete the dwelling and ${num(gone, "memory", "memories")}`) : t(`去除源流，删 ${gone} 条、留 ${own.length - gone} 条`, `Remove the dwelling, delete ${gone}, keep ${own.length - gone}`);
  };
  all.onclick = () => { const on = !boxes.every((b) => b.checked); boxes.forEach((b) => { b.checked = on; }); draw(); };
  boxes.forEach((b) => { b.onchange = draw; });
  const choice = (value: typeof mode, name: string) => {
    const input = h("input", { type: "radio", name: "with", checked: value === mode });
    input.onchange = () => { mode = value; draw(); };
    return h("label", { className: "check mode" }, input, name);
  };
  const dialog: HTMLDialogElement = h("dialog", { className: "wide", onclose: () => dialog.remove() },
    h("h3", {}, t(`删除“${item.name}”吗？`, `Delete “${item.name}”?`)),
    ...(own.length ? [
      h("p", {}, t(`有 ${own.length} 条专属记忆，只放在这个源流里。`, `${num(own.length, "memory is", "memories are")} used only in this dwelling.`)),
      choice("none", t("删除源流和专属记忆", "Delete the dwelling and the memories used only here")), choice("keep", t("去除源流但保留全部专属记忆", "Remove the dwelling but keep all of these memories")), choice("some", t("去除源流但保留部分专属记忆", "Remove the dwelling but keep some of these memories")), list,
    ] : []),
    others ? h("p", { className: "hint" }, t(`另外 ${others} 条别的源流也在用，会留下。`, `${num(others, "other memory is", "other memories are")} also used in other dwellings and will stay.`)) : null,
    h("p", { className: "hint" }, t(`${after}${own.length ? memoriesAfter : ""}留下的记忆一直在记忆库里。`, `${after}${own.length ? memoriesAfter : ""}The memories you keep stay in the Memory Library.`)),
    h("div", { className: "row" }, h("button", { autofocus: true, onclick: () => dialog.close() }, t("取消", "Cancel")), yes));
  yes.onclick = () => { const ids = going(); dialog.close(); void setDeleted(item, true, ids); };
  draw();
  document.body.append(dialog);
  dialog.showModal();
}

async function setDeleted(item: DwellingItem, deleted: boolean, ids: string[] = []) {
  try {
    const { memories, cleared } = await api.deleteDwelling(item.id, deleted, ids);
    await refresh();
    if (deleted) toast(t(`已删除“${item.name}”${memories ? `和里面的 ${memories} 条记忆` : ""}。`, `“${item.name}” deleted${memories ? `, together with ${num(memories, "memory", "memories")}` : ""}.`), { label: t("撤销", "Undo"), run: () => void setDeleted(item, false) });
    else toast(t(`已找回“${item.name}”${memories ? `，还有一起删掉的 ${memories} 条记忆` : ""}。${cleared ? `另外 ${cleared} 条已经过了保留时间，清空了，找不回来。` : ""}`, `“${item.name}” restored${memories ? `, together with ${num(memories, "memory", "memories")}` : ""}.${cleared ? ` ${num(cleared, "memory was", "memories were")} kept past the time limit and erased, and can't be restored.` : ""}`));
  } catch (error) {
    toast(message(error));
  }
}

function dwellingCard(item: DwellingItem): HTMLElement {
  if (item.error) return h("div", { className: "card" }, h("div", {}, h("strong", {}, item.name), h("span", { className: "warning" }, item.error)), menu(item));
  return h("div", { className: "card" }, logo(),
    h("div", {}, h("a", { href: "#/" + encodeURIComponent(item.id) }, item.name), h("span", { className: "hint" }, t(`${item.memory_count} 条记忆${item.unsure ? `，${item.unsure} 个位置待确认` : ""}`, `${num(item.memory_count ?? 0, "memory", "memories")}${item.unsure ? `, ${num(item.unsure, "place")} to review` : ""}`))),
    menu(item), h("span", { className: "go", ariaHidden: "true" }, "→"));
}

/** 首页最上面的记忆库入口。 */
function libraryCard(memories: LibraryMemory[]): HTMLElement {
  const alive = memories.filter((m) => !m.deleted_at);
  const loose = alive.filter((m) => !m.uses.length).length;
  return h("div", { className: "card pool" }, h("span", { className: "logo", ariaHidden: "true", innerHTML: WAVES }),
    h("div", {}, h("a", { href: LIBRARY }, t("记忆库", "Memory Library")), h("span", { className: "hint" }, t(`${alive.length} 条记忆${loose ? `，${loose} 条还没放进源流` : ""}`, `${num(alive.length, "memory", "memories")}${loose ? `, ${loose} not in any dwelling yet` : ""}`))),
    h("span", { className: "go", ariaHidden: "true" }, "→"));
}

let refresh = async () => {};

async function home() {
  document.title = "追洄 · Walk Back In";
  const pool = h("div", { className: "cards" });
  const list = h("div", { className: "cards" }, t("正在读取……", "Loading…"));
  const gone = h("details", { className: "gone", hidden: true });
  const make = newDwelling();
  const language = h("button", { className: "plain language", lang: chinese ? "en" : "zh-CN", onclick: switchLanguage }, chinese ? "English" : "中文");
  app.replaceChildren(sky(), language, h("main", { className: "home" },
    h("header", {}, logo(), h("h1", {}, "追洄 · Walk Back In")), pool, list, make, gone));
  refresh = async () => {
    try {
      const items = await api.list();
      // 记忆库读不出来时，源流也照样列出来
      await api.memories().then(({ memories }) => pool.replaceChildren(libraryCard(memories)),
        (error) => pool.replaceChildren(h("p", { className: "warning" }, message(error))));
      const here = items.filter((item) => !item.deleted);
      const away = items.filter((item) => item.deleted);
      if (!items.length) make.open = true;
      list.replaceChildren(...(here.length ? here.map(dwellingCard) : [t("还没有源流。在下面选一个模型，建第一个。", "No dwellings yet. Choose a model below to create your first one.")]));
      gone.hidden = !away.length;
      gone.replaceChildren(h("summary", {}, t(`已删除 ${away.length} 个，可以找回`, `${num(away.length, "deleted dwelling")}, can be restored`)), ...away.map((item) => h("div", { className: "row" },
        h("div", {}, item.name, h("small", {}, t(`${item.memory_count} 条记忆${item.cleared_count ? `，其中 ${item.cleared_count} 条已清空` : ""}`, `${num(item.memory_count ?? 0, "memory", "memories")}${item.cleared_count ? `, ${item.cleared_count} already erased` : ""}`)), h("small", {}, item.strange.length
          ? t(`不会自动清空：文件夹里有程序不认识、或还有用的文件（${listOf(item.strange.slice(0, 3))}${item.strange.length > 3 ? " 等" : ""}）`, `Won't be erased automatically: the folder holds files that the program doesn't know or that are still needed (${listOf(item.strange.slice(0, 3))}${item.strange.length > 3 ? ", …" : ""})`) : daysLeft(item.clears_at))),
        item.strange.length ? h("button", { onclick: () => void api.showFolder(item.id).catch((error) => toast(message(error))) }, t("打开文件夹", "Open folder")) : null,
        h("button", { onclick: () => void setDeleted(item, false) }, t("找回", "Restore")))));
    } catch (error) {
      list.replaceChildren(h("p", { className: "warning" }, message(error)));
    }
  };
  await refresh();
}

// 点菜单外面，或按 Esc，就收起菜单
const closeMenu = (keep?: Node) => {
  for (const box of document.querySelectorAll<HTMLDetailsElement>(".more[open]")) if (!keep || !box.contains(keep)) box.open = false;
};
addEventListener("click", (event) => closeMenu(event.target as Node));
addEventListener("keydown", (event) => { if (event.key === "Escape") closeMenu(); });

/** 网页已经更新、但后台还是旧的：这时保存会出错，先说清楚。没问题就返回空的。 */
let checked = false;
async function outdated(): Promise<string> {
  if (checked) return "";
  try {
    checked = (await api.hello()).version === 8;
    return checked ? "" : t("程序更新了。请关掉启动时的黑色窗口，再双击一次“启动.bat”。", "The program has been updated. Please close the black window and double-click “start.bat” again.");
  } catch (error) {
    return message(error);
  }
}

let leaving = false;
let current = location.hash;

async function route() {
  if (leaving) { leaving = false; return; }
  if (screen && !(await screen.canLeave())) {
    // 用户选了“继续写”，把地址改回来
    leaving = true;
    location.hash = current;
    return;
  }
  screen?.dispose();
  screen = null;
  current = location.hash;
  const id = decodeURIComponent(location.hash.replace(/^#\/?/, ""));
  const problem = await outdated();
  if (current !== location.hash) return; // 等的时候又去了别的页面
  if (problem) {
    app.replaceChildren(h("main", { className: "home" }, h("p", { className: "warning" }, problem)));
    return;
  }
  if (!id) return home();
  const mine = (screen = location.hash === LIBRARY ? new LibraryScreen(app) : new DwellingScreen(app, id));
  try {
    await mine.open();
  } catch (error) {
    if (screen !== mine) return;
    toast(message(error));
    screen.dispose();
    screen = null;
    app.replaceChildren(h("main", { className: "home" }, h("p", { className: "warning" }, message(error)), h("a", { href: "#/" }, t("返回", "Back"))));
  }
}

addEventListener("hashchange", route);
addEventListener("beforeunload", (event) => {
  if (screen?.hasUnsaved) event.preventDefault();
});
void route();
