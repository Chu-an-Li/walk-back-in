// 和 Python 后端说话的地方。所有请求都只发给本机。
import { chinese, t } from "./i18n";

export type Vec3 = [number, number, number];

export interface ModelObject {
  node_index: number;
  name: string;
  path: string[];
  palace_id: string | null;
  triangles: number;
  box_min: Vec3 | null;
  box_max: Vec3 | null;
}

export interface Summary {
  file_size: number;
  object_count: number;
  triangles: number;
  with_id: number;
  repeated_ids: number;
  unnamed: number;
  repeated_names: number;
  box_min: Vec3;
  box_max: Vec3;
  size: Vec3;
  warnings: string[];
}

export interface View {
  position: Vec3; // 脚底
  yaw: number;
  pitch: number;
}

/** 记忆怎么出现 */
export interface Recall {
  mode: "near" | "gaze" | "click" | "hidden";
  distance: number;
  gaze_seconds: number;
  glow: boolean;
  autoplay: boolean;
}

/** 更新模型时给一个位置的结果。id 编号一样；score 分数够高；same 坐标没变；confirm 要用户确认；lost 没找到；chosen 用户选的。 */
export interface Match {
  status: "id" | "score" | "same" | "confirm" | "lost" | "chosen";
  score: number | null;
  reasons: string[];
  candidates: Candidate[];
}

export interface Candidate {
  node_index: number;
  name: string;
  score: number | null;
  reasons: string[];
  position: Vec3; // 选它的话，记忆会落在这里
  view: View | null;
}

export interface Place {
  id: string;
  kind: "object" | "point";
  label: string;
  position: Vec3;
  radius?: number;
  object?: ModelObject;
  view?: View;
  recall?: Recall | null; // 这个光球统一的出现方式；空的表示不统一
  model_version: string;
  match?: Match;
  unsure?: "confirm" | "lost"; // 更新模型后还没对上，先留在原来的坐标
}

/** 最近一次更新模型的情况。back 是可以换回的那一版，空的表示不能换。 */
export interface UpdateInfo {
  at: string;
  name: string;
  undone: boolean;
  back: string | null;
  back_name: string;
  start_changed: boolean;
}

export interface NewPlace {
  kind: "object" | "point";
  label: string;
  position: Vec3;
  radius?: number;
  node_index?: number;
  view: View;
  model_version: string;
}

export interface MediaFile {
  id: string;
  original_name: string;
  kind: "text" | "image" | "audio" | "video";
  size: number;
}

/** 一条记忆的内容。存在总的记忆海里，放了它的源流都共用这一份。 */
export interface Memory {
  id: string;
  title: string;
  text: string;
  files: MediaFile[];
  created_at: string;
  updated_at: string;
  deleted_at: string | null;
  versions: number; // 历史里有几版
}

/** 改动前的一版。at 是改动的时间。 */
export interface Version {
  id: string;
  at: string;
  title: string;
  text: string;
  files: MediaFile[];
}

/** 放在某个源流里的记忆：内容，加上位置和出现方式。 */
export interface Placed extends Memory {
  placed_id: string;
  place_id: string;
  recall: Recall | null; // 自己的出现方式，空的表示跟随整个源流；光球统一设置时暂不生效
  removed_at: string | null; // 从这个位置拿掉了
  elsewhere: string[]; // 还放在哪些地方
}

/** 删除的记忆（days）和源流（dwelling_days）各保留多少天。held 是暂时不清空的原因：电脑时间不对，或设置文件坏了。 */
export interface Keep {
  days: number | null;
  dwelling_days: number | null;
  choices: number[];
  held: "clock" | "settings" | null;
}

/** 记忆海里的记忆，带上它放在哪些地方。 */
export interface LibraryMemory extends Memory {
  clears_at: string | null; // 删除了的，什么时候清空
  uses: { placed_id: string; dwelling: string; name: string; deleted: boolean; label: string }[];
}

export interface OpenedDwelling {
  id: string;
  dwelling: { name: string; current_version: string; start: View | null; recall: Recall };
  places: Place[];
  memories: Placed[];
  missing: number; // 位置还在、但记忆海里找不到内容的有几条
  update: UpdateInfo | null;
  objects: ModelObject[];
  summary: Summary;
}

export interface DwellingItem {
  id: string;
  name: string;
  memory_count: number | null; // 已删除的，是找回后会有几条，加上已经清空的
  cleared_count: number; // 其中到期清空、找不回来的
  clears_at: string | null; // 删除了的，什么时候清空；空的表示暂时不清空
  strange: string[]; // 文件夹里有这些不认识的文件，所以不会自动清空
  update: UpdateInfo | null;
  unsure: number; // 更新模型后，有几个位置还没对上
  only_here: number; // 只放在这个源流里的记忆有几条
  error: string | null;
  deleted: boolean;
}

async function request<T>(url: string, method = "GET", body?: FormData): Promise<T> {
  let reply: Response;
  try {
    reply = await fetch(url, { method, body, headers: { "X-Language": chinese ? "zh" : "en" } });
  } catch {
    throw new Error(t("连不上程序。请看看启动时的窗口是不是还开着。", "Can't reach the program. Please check that the window it runs in is still open."));
  }
  const data = await reply.json().catch(() => null);
  if (!reply.ok) throw new Error(data?.error ?? t(`出错了（${reply.status}），没有完成。`, `Something went wrong (${reply.status}). The action was not completed.`));
  return data as T;
}

function form(data: unknown, files: File[] = []): FormData {
  const body = new FormData();
  body.append("data", JSON.stringify(data));
  for (const file of files) body.append("files", file, file.name);
  return body;
}

const base = (dwelling: string) => `/api/dwellings/${encodeURIComponent(dwelling)}`;

export const api = {
  hello: () => request<{ version?: number }>("/api/hello"),
  list: () => request<DwellingItem[]>("/api/dwellings"),
  open: (dwelling: string) => request<OpenedDwelling>(base(dwelling)),
  create(name: string, model: File) {
    const body = new FormData();
    body.append("name", name);
    body.append("model", model, model.name);
    return request<{ id: string; summary: Summary }>("/api/dwellings", "POST", body);
  },
  updateModel(dwelling: string, model: File) {
    const body = new FormData();
    body.append("model", model, model.name);
    return request<UpdateInfo>(`${base(dwelling)}/model`, "POST", body);
  },
  switchBack: (dwelling: string, version: string) => request<UpdateInfo>(`${base(dwelling)}/model/back`, "POST", form({ version })),
  /** 更新模型后，由用户决定一个位置放在哪里。 */
  resolve: (dwelling: string, place: string, data: { to: "object" | "point" | "stay"; node_index?: number; position?: Vec3; view?: View | null; model_version: string }) =>
    request<Place>(`${base(dwelling)}/places/${place}/where`, "PUT", form(data)),
  rename: (dwelling: string, name: string) => request<{ name: string }>(`${base(dwelling)}/name`, "PUT", form({ name })),
  deleteDwelling: (dwelling: string, deleted: boolean, memories: string[] = []) =>
    request<{ memories: number; cleared: number }>(`${base(dwelling)}/deleted`, "POST", form({ deleted, memories })),
  showFolder: (dwelling: string) => request<object>(`${base(dwelling)}/folder`, "POST"),
  setStart: (dwelling: string, view: View) => request<View>(`${base(dwelling)}/start`, "PUT", form(view)),
  setRecall: (dwelling: string, recall: Recall) => request<Recall>(`${base(dwelling)}/recall`, "PUT", form(recall)),
  /** 放一条记忆：新写的，或记忆海里已有的（data 里给 memory_id）。 */
  add: (dwelling: string, data: object, files: File[]) =>
    request<{ place: Place; memory: Placed }>(`${base(dwelling)}/memories`, "POST", form(data, files)),
  editPlaced: (dwelling: string, placed: string, data: object, files: File[]) =>
    request<Placed>(`${base(dwelling)}/placed/${placed}`, "PUT", form(data, files)),
  /** 光球的设置：统一的出现方式（null 是不统一），和里面记忆的顺序。 */
  editPlace: (dwelling: string, place: string, recall: Recall | null, order: string[]) =>
    request<Place>(`${base(dwelling)}/places/${place}`, "PUT", form({ recall, order })),
  setRemoved: (dwelling: string, placed: string, removed: boolean) =>
    request<Placed>(`${base(dwelling)}/placed/${placed}/removed`, "POST", form({ removed })),
  modelUrl: (dwelling: string, version: string) => `${base(dwelling)}/models/${version}`,

  memories: () => request<{ memories: LibraryMemory[]; broken: string[]; keep: Keep }>("/api/memories"),
  newMemory: (data: object, files: File[]) => request<Memory>("/api/memories", "POST", form(data, files)),
  edit: (id: string, data: object, files: File[]) => request<Memory>(`/api/memories/${id}`, "PUT", form(data, files)),
  history: (id: string) => request<Version[]>(`/api/memories/${id}/history`),
  restoreVersion: (memory: Memory, version: string) =>
    request<Memory>(`/api/memories/${memory.id}/history/${version}`, "POST", form({ updated_at: memory.updated_at })),
  setDeleted: (memory: Memory, deleted: boolean) =>
    request<Memory>(`/api/memories/${memory.id}/deleted`, "POST", form({ deleted, updated_at: memory.updated_at })),
  /** 改保留多久。会因此马上清空的记忆，和源流，先在 needs、dwellings 里还回来，用户同意后放进 agreed 再发一次。 */
  setKeep: (days: number, dwelling_days: number, agreed: string[] = [], agreed_dwellings: string[] = []) =>
    request<{ needs: string[]; dwellings: string[] }>("/api/memories/keep", "PUT", form({ days, dwelling_days, agreed, agreed_dwellings })),
  showLibrary: () => request<object>("/api/memories/folder", "POST"),
  mediaUrl: (file: string, download = false) => `/api/media/${file}${download ? "?download=true" : ""}`,
};
