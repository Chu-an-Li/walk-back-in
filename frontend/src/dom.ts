import { t } from "./i18n";
import katex from "katex";
import "katex/dist/katex.min.css";

export type Child = Node | string | null | undefined | false;

/** 造一个网页元素。文字一律当普通文字处理，不会被当成代码执行。 */
export function h<K extends keyof HTMLElementTagNameMap>(
  tag: K,
  props: Partial<Omit<HTMLElementTagNameMap[K], "style">> = {},
  ...children: Child[]
): HTMLElementTagNameMap[K] {
  const element = Object.assign(document.createElement(tag), props);
  element.append(...children.filter((c): c is Node | string => c !== null && c !== undefined && c !== false));
  return element;
}

/** 小标志：水流的漩涡，中间有一点光。 */
export function logo(): HTMLElement {
  return h("span", { className: "logo", ariaHidden: "true", innerHTML: `<svg viewBox="0 0 48 48"><path fill="#c9973f" d="M29.2 24.0C29.2 24.4 29.4 25.4 29.3 26.2C29.2 26.9 28.9 27.7 28.4 28.4C28.0 29.1 27.4 29.8 26.6 30.4C25.9 30.9 25.0 31.3 24.0 31.5C23.0 31.7 21.9 31.8 20.9 31.6C19.8 31.4 18.6 31.0 17.7 30.3C16.7 29.7 15.7 28.8 15.0 27.7C14.3 26.7 13.7 25.3 13.4 24.0C13.2 22.7 13.1 21.1 13.4 19.6C13.8 18.2 14.4 16.6 15.3 15.3C16.2 14.0 17.5 12.7 18.9 11.8C20.4 10.8 22.2 10.1 24.0 9.8C25.8 9.5 27.9 9.5 29.8 10.0C31.7 10.4 33.8 11.3 35.5 12.5C37.2 13.8 38.8 15.5 39.9 17.4C41.1 19.3 42.0 21.7 42.3 24.0C42.7 26.3 42.6 29.0 41.9 31.4C41.3 33.8 40.1 36.4 38.5 38.5C36.9 40.6 34.7 42.6 32.3 44.0C29.9 45.3 25.4 46.2 24.0 46.6C25.3 46.0 29.6 44.4 31.8 42.8C34.0 41.2 35.8 39.1 37.1 37.1C38.4 35.0 39.2 32.6 39.6 30.4C39.9 28.3 39.8 26.0 39.4 24.0C38.9 22.0 38.0 20.1 37.0 18.6C35.9 17.1 34.5 15.8 33.1 14.9C31.7 14.0 30.0 13.4 28.5 13.1C27.0 12.8 25.4 12.8 24.0 13.1C22.6 13.4 21.2 14.0 20.1 14.7C19.0 15.4 18.1 16.4 17.4 17.4C16.7 18.4 16.2 19.6 15.9 20.7C15.7 21.8 15.7 23.0 15.8 24.0C16.0 25.0 16.4 26.1 16.9 26.9C17.4 27.8 18.2 28.5 18.9 29.1C19.6 29.7 20.5 30.1 21.4 30.3C22.2 30.5 23.2 30.5 24.0 30.4C24.8 30.3 25.6 30.0 26.3 29.6C27.0 29.2 27.6 28.7 28.1 28.1C28.5 27.5 28.9 26.8 29.1 26.1C29.2 25.4 29.2 24.3 29.2 24.0ZM21.4 28.5C21.1 28.3 20.0 28.0 19.5 27.5C18.9 27.0 18.3 26.4 17.9 25.6C17.6 24.9 17.3 24.0 17.2 23.1C17.1 22.2 17.2 21.2 17.5 20.2C17.8 19.3 18.3 18.3 19.0 17.5C19.7 16.7 20.6 15.9 21.7 15.4C22.7 14.8 24.0 14.4 25.3 14.3C26.5 14.3 28.0 14.4 29.3 14.9C30.6 15.3 32.0 16.1 33.1 17.0C34.2 18.0 35.2 19.4 35.9 20.8C36.6 22.3 37.1 24.0 37.1 25.7C37.2 27.4 37.0 29.4 36.3 31.1C35.7 32.8 34.6 34.6 33.3 36.1C31.9 37.5 30.1 38.8 28.2 39.7C26.3 40.5 24.0 41.1 21.7 41.1C19.5 41.1 17.0 40.8 14.8 39.9C12.6 39.0 10.4 37.6 8.6 35.8C6.8 34.1 5.2 31.8 4.2 29.3C3.2 26.9 2.5 23.9 2.6 21.2C2.6 18.4 4.1 14.1 4.4 12.7C4.3 14.1 3.5 18.7 3.8 21.3C4.1 24.0 5.0 26.6 6.1 28.8C7.3 30.9 8.9 32.8 10.6 34.3C12.3 35.7 14.4 36.7 16.3 37.3C18.2 37.9 20.3 38.1 22.2 37.9C24.0 37.8 25.8 37.2 27.3 36.4C28.8 35.7 30.2 34.5 31.2 33.4C32.2 32.2 33.0 30.8 33.4 29.5C33.9 28.1 34.1 26.6 34.0 25.3C33.9 24.0 33.6 22.7 33.0 21.6C32.5 20.5 31.8 19.5 30.9 18.7C30.1 17.9 29.1 17.3 28.1 16.9C27.1 16.6 26.0 16.4 25.0 16.4C24.0 16.4 23.0 16.7 22.1 17.0C21.3 17.4 20.5 18.0 19.9 18.6C19.2 19.2 18.7 20.0 18.4 20.8C18.1 21.6 18.0 22.4 18.0 23.2C18.0 24.0 18.1 24.8 18.4 25.5C18.7 26.2 19.2 26.8 19.7 27.3C20.2 27.8 21.1 28.3 21.4 28.5ZM21.4 19.5C21.7 19.3 22.5 18.6 23.3 18.3C24.0 18.1 24.8 17.9 25.6 17.9C26.4 18.0 27.4 18.2 28.2 18.5C29.0 18.9 29.9 19.5 30.5 20.2C31.2 21.0 31.8 21.9 32.1 22.9C32.5 23.9 32.7 25.2 32.6 26.3C32.6 27.5 32.3 28.8 31.7 29.9C31.2 31.1 30.3 32.2 29.3 33.1C28.2 34.0 26.9 34.9 25.5 35.3C24.1 35.8 22.4 36.0 20.8 35.9C19.2 35.8 17.5 35.3 15.9 34.5C14.4 33.7 12.9 32.5 11.7 31.1C10.5 29.7 9.5 27.9 8.9 26.0C8.4 24.1 8.1 21.9 8.3 19.8C8.6 17.7 9.2 15.4 10.3 13.5C11.4 11.5 13.0 9.6 14.8 8.1C16.7 6.7 19.1 5.4 21.5 4.8C23.9 4.1 26.7 3.8 29.3 4.2C31.9 4.5 34.8 5.4 37.2 6.8C39.5 8.3 42.5 11.7 43.6 12.7C42.4 11.9 38.9 8.9 36.4 7.8C33.9 6.7 31.2 6.2 28.8 6.1C26.4 6.0 23.9 6.5 21.8 7.3C19.7 8.1 17.8 9.3 16.3 10.7C14.8 12.1 13.6 13.8 12.9 15.4C12.1 17.1 11.7 19.0 11.6 20.7C11.5 22.4 11.8 24.1 12.3 25.5C12.8 27.0 13.6 28.4 14.6 29.5C15.5 30.5 16.7 31.4 17.9 32.0C19.0 32.6 20.4 32.9 21.6 33.0C22.8 33.2 24.1 33.0 25.1 32.7C26.2 32.3 27.3 31.7 28.1 31.1C28.9 30.4 29.6 29.5 30.1 28.7C30.6 27.8 30.8 26.8 31.0 25.9C31.1 24.9 31.0 24.0 30.7 23.1C30.5 22.3 30.1 21.4 29.6 20.8C29.1 20.1 28.4 19.6 27.7 19.2C27.0 18.8 26.2 18.5 25.5 18.4C24.8 18.3 24.0 18.4 23.3 18.6C22.6 18.8 21.7 19.3 21.4 19.5Z"/><circle cx="24" cy="24" r="2.8" fill="#f0bf5c"/></svg>` });
}

/** 把图片放大看。点一下或按 Esc 关掉。 */
export function showPhoto(src: string, alt: string) {
  const dialog = h("dialog", { className: "photo", onclick: () => dialog.close(), onclose: () => dialog.remove() }, h("img", { src, alt }));
  document.body.append(dialog);
  dialog.showModal();
}

/** 显示文字，其中 $...$ 和 $$...$$ 里的内容按公式显示。 */
export function richText(text: string): HTMLElement {
  const box = h("div", { className: "text" });
  const pattern = /\$\$([\s\S]+?)\$\$|\$(?!\s)([^$\n]+?)(?<!\s)\$(?!\d)/g;
  let last = 0;
  for (const match of text.matchAll(pattern)) {
    box.append(text.slice(last, match.index));
    const span = h("span");
    katex.render(match[1] ?? match[2], span, { displayMode: match[1] !== undefined, throwOnError: false });
    box.append(span);
    last = match.index + match[0].length;
  }
  box.append(text.slice(last));
  return box;
}

let toastTimer = 0;

/** 屏幕下方的短提示，可以带一个按钮（比如“撤销”）。 */
export function toast(message: string, action?: { label: string; run: () => void }) {
  document.querySelector(".toast")?.remove();
  const box = h("div", { className: "toast", role: "status" }, message);
  if (action) box.append(h("button", { onclick: () => { box.remove(); action.run(); } }, action.label));
  document.body.append(box);
  clearTimeout(toastTimer);
  toastTimer = window.setTimeout(() => box.remove(), action ? 9000 : 5000);
}

/** 弹窗问一个问题，返回用户是否同意。question 可以是几段文字和元素。 */
export function ask(question: Child | Child[], yes: string, no: string): Promise<boolean> {
  return new Promise((resolve) => {
    const dialog = h("dialog", {}, h("div", { className: "question" }, ...[question].flat()));
    const finish = (answer: boolean) => { dialog.close(); dialog.remove(); resolve(answer); };
    dialog.append(h("div", { className: "row" },
      h("button", { onclick: () => finish(false), autofocus: true }, no),
      h("button", { className: "danger", onclick: () => finish(true) }, yes)));
    dialog.addEventListener("cancel", (e) => { e.preventDefault(); finish(false); });
    document.body.append(dialog);
    dialog.showModal();
  });
}

/** 弹窗改一行字。save 出错时弹窗不关，写的字还在。 */
export function edit(title: string, value: string, save: (text: string) => Promise<void>) {
  const input = h("input", { type: "text", value, maxLength: 60, required: true, ariaLabel: title });
  const status = h("p", { className: "warning", role: "alert" });
  const button = h("button", { className: "main", type: "submit" }, t("保存", "Save"));
  const dialog: HTMLDialogElement = h("dialog", { onclose: () => dialog.remove() }, h("form", {
    onsubmit: async (event: SubmitEvent) => {
      event.preventDefault();
      if (button.disabled) return;
      button.disabled = true;
      try {
        await save(input.value);
        dialog.close();
      } catch (error) {
        status.textContent = message(error);
        button.disabled = false;
      }
    },
  }, h("h3", {}, title), input, status, h("div", { className: "row" }, h("button", { type: "button", onclick: () => dialog.close() }, t("取消", "Cancel")), button)));
  document.body.append(dialog);
  dialog.showModal();
  input.select();
}

export function message(error: unknown): string {
  return error instanceof Error ? error.message : String(error);
}
