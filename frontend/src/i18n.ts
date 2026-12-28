// 界面语言。每句话的中文和英文写在一起：t("中文", "English")。
// 第一次打开时看浏览器的语言，之后记住用户选的。换语言会刷新网页，所以只在首页切换。

const KEY = "language";
const saved = localStorage.getItem(KEY);

export const chinese = saved ? saved === "zh" : navigator.language.toLowerCase().startsWith("zh");
export const locale = chinese ? "zh-CN" : "en";
document.documentElement.lang = locale;

export const t = (zh: string, en: string): string => (chinese ? zh : en);

/** 英文的单数和复数：num(1, "memory", "memories") 是 "1 memory" */
export const num = (n: number, one: string, many = one + "s"): string => `${n.toLocaleString("en")} ${n === 1 ? one : many}`;
export const listOf = (items: string[]): string => items.join(chinese ? "、" : ", ");
export const when = (time: string): string => new Date(time).toLocaleString(locale);

export function switchLanguage(): void {
  localStorage.setItem(KEY, chinese ? "en" : "zh");
  location.reload();
}
