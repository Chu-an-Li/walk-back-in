// 3D 世界：加载模型、第一人称行走、点选、光点。
// 坐标和 GLB 文件一致：单位米，Y 朝上。物体一律用 glTF 节点索引来认。
import { num, t } from "./i18n";
import * as THREE from "three";
import { DRACOLoader } from "three/examples/jsm/loaders/DRACOLoader.js";
import { GLTFLoader } from "three/examples/jsm/loaders/GLTFLoader.js";
import { MeshoptDecoder } from "three/examples/jsm/libs/meshopt_decoder.module.js";
import { RoomEnvironment } from "three/examples/jsm/environments/RoomEnvironment.js";
import { MeshBVH, acceleratedRaycast } from "three-mesh-bvh";
import type { ModelObject, Place, Vec3, View } from "./api";

const EYE = 1.6; // 眼睛离地高度
const BODY = 0.25; // 身体半径，离墙多近会停下
const STEP = 0.5; // 能直接迈上去的高度
const WALK = 3; // 走路，米/秒
const RUN = 8; // 按住 Shift

export interface Pick {
  node_index: number;
  position: Vec3;
}

export class World {
  onPick: (pick: Pick | null) => void = () => {};
  onPlace: (placeId: string) => void = () => {};
  onFly: (flying: boolean) => void = () => {};
  onHover: (placeId: string | null) => void = () => {}; // 鼠标移到光点上
  onTick: (seconds: number) => void = () => {}; // 每一帧
  onDraw: () => void = () => {}; // 画面重画之后

  private renderer = new THREE.WebGLRenderer({ antialias: true });
  private scene = new THREE.Scene();
  private camera = new THREE.PerspectiveCamera(70, 1, 0.05, 1000);
  private ray = new THREE.Raycaster();
  // 看不见的“替身”，和原物体共用形状，专门用来碰撞和点选
  private colliders: THREE.Mesh[] = [];
  private boxes = new Map<THREE.Mesh, THREE.Box3>();
  private nearby: THREE.Mesh[] = [];
  private nearbyAt = new THREE.Vector2(Infinity, Infinity);
  private feet = new THREE.Vector3();
  private yaw = 0;
  private pitch = 0;
  private falling = 0;
  private flying = false;
  private keys = new Set<string>();
  private markers = new Map<string, THREE.Sprite>();
  private glow = glowTexture();
  private pointer: THREE.Vector2 | null = null; // 鼠标在画面上的位置
  private pointerMoved = false;
  private hovered: string | null = null;
  private highlight = new THREE.Group();
  private region: THREE.Mesh;
  private stopEvents = new AbortController();
  private resizer: ResizeObserver;
  private lastTime = performance.now();
  // 画面没变化就不重画，把显卡让给别的程序
  private changed = true;
  private settled = false; // 是否已经站稳
  private drawnHover = "";
  private drawn = ""; // 上次画的时候人在哪、看哪边

  constructor(private container: HTMLElement) {
    this.renderer.setPixelRatio(Math.min(devicePixelRatio, 1.5));
    container.append(this.renderer.domElement);
    this.scene.background = new THREE.Color(0xbfd3e0);
    const maker = new THREE.PMREMGenerator(this.renderer);
    this.scene.environment = maker.fromScene(new RoomEnvironment()).texture;
    this.scene.environmentIntensity = 0.3;
    maker.dispose();
    // 光从四面八方来，地面也往上反光，所以白墙和天花板看起来是白的；太阳只弱弱地分出明暗
    const sun = new THREE.DirectionalLight(0xfff3df, 1);
    sun.position.set(0.5, 1, 0.3);
    this.scene.add(new THREE.HemisphereLight(0x959595, 0xfffcf6, 2.2), sun, this.highlight);
    this.region = new THREE.Mesh(
      new THREE.SphereGeometry(1, 32, 16),
      new THREE.MeshBasicMaterial({ color: 0xffb84d, transparent: true, opacity: 0.2, side: THREE.DoubleSide, depthWrite: false }),
    );
    this.region.visible = false;
    this.scene.add(this.region);
    this.resizer = new ResizeObserver(() => this.resize());
    this.resizer.observe(container);
    this.listen();
  }

  // ---------- 加载 ----------

  async load(url: string, objects: ModelObject[], onProgress: (part: number) => void) {
    const draco = new DRACOLoader();
    const loader = new GLTFLoader().setDRACOLoader(draco).setMeshoptDecoder(MeshoptDecoder);
    const gltf = await loader.loadAsync(url, (e) => e.total && onProgress(e.loaded / e.total));
    draco.dispose();
    if (this.stopEvents.signal.aborted) return;
    this.scene.add(gltf.scene);
    gltf.scene.updateMatrixWorld(true);

    const material = new THREE.MeshBasicMaterial({ side: THREE.DoubleSide });
    const known = new Set(objects.map((o) => o.node_index));
    const found = new Set<number>();
    gltf.scene.traverse((item) => {
      if (!(item instanceof THREE.Mesh)) return;
      // 斜着看远处的地面和墙时，细的砖缝也清楚
      if (item.material.map) item.material.map.anisotropy = 8;
      // 一个 glTF 物体可能被拆成几块，往上找，直到找到它的节点索引
      let node: number | undefined;
      for (let up: THREE.Object3D | null = item; up && node === undefined; up = up.parent) {
        node = gltf.parser.associations.get(up)?.nodes;
      }
      if (node === undefined || !known.has(node)) return;
      found.add(node);
      const geometry = item.geometry as THREE.BufferGeometry;
      geometry.boundsTree ??= new MeshBVH(geometry);
      const collider = new THREE.Mesh(geometry, material);
      collider.raycast = acceleratedRaycast;
      collider.matrixAutoUpdate = false;
      collider.matrixWorld.copy(item.matrixWorld);
      collider.userData.node = node;
      geometry.computeBoundingBox();
      this.boxes.set(collider, geometry.boundingBox!.clone().applyMatrix4(item.matrixWorld));
      this.colliders.push(collider);
    });
    const missing = objects.filter((o) => o.triangles > 0 && !found.has(o.node_index)).length;
    if (missing) throw new Error(t(`有 ${missing} 个物体对不上号。为了不放错地方，先不打开。请到项目的 GitHub 页面反馈。`, `${num(missing, "object")} couldn't be matched to the file. To avoid putting memories in the wrong place, the model wasn't opened. Please report this on the project's GitHub page.`));

    const all = new THREE.Box3();
    for (const box of this.boxes.values()) all.union(box);
    this.camera.far = Math.max(200, all.getSize(new THREE.Vector3()).length() * 2);
    this.camera.updateProjectionMatrix();
    this.renderer.setAnimationLoop(() => this.frame());
  }

  /** 没设过起点时，在模型中间附近找一块头顶不低于 1.8 米的平地。 */
  findStart(): View {
    const all = new THREE.Box3();
    for (const box of this.boxes.values()) all.union(box);
    const middle = all.getCenter(new THREE.Vector3());
    const size = all.getSize(new THREE.Vector3());
    const spots: THREE.Vector3[] = [];
    for (let i = -4; i <= 4; i++) {
      for (let j = -4; j <= 4; j++) {
        spots.push(new THREE.Vector3(middle.x + (i / 10) * size.x, all.max.y + 1, middle.z + (j / 10) * size.z));
      }
    }
    const floors: THREE.Vector3[] = [];
    for (const spot of spots) {
      const hits = this.cast(spot, new THREE.Vector3(0, -1, 0), size.y + 2, this.colliders, false);
      // 从最低的往上找，找到一个就停：有房间就进房间，不站到屋顶上
      const floor = hits.findLast((hit, k) => {
        const above = hits[k - 1];
        const below = hits[k + 1];
        if (Math.abs(normalOf(hit).y) < 0.7) return false; // 不是平的（有的模型面朝反了，所以上下都算）
        if (above && (hit.distance - above.distance < 1.8 || (normalOf(above).y > 0 && hit.distance - above.distance > 4))) return false; // 太矮，或在实心物体里面
        if (below && below.distance - hit.distance > 0.3 && below.distance - hit.distance < 1.8) return false; // 多半是桌面
        return !this.blocked(hit.point, 0.4);
      });
      if (floor) floors.push(floor.point);
    }
    // 离中间近的优先；比一般地面高很多的（比如屋顶）往后排
    const heights = floors.map((f) => f.y).sort((a, b) => a - b);
    const usual = heights[Math.floor(heights.length / 2)];
    const score = (f: THREE.Vector3) => Math.hypot(f.x - middle.x, f.z - middle.z) + 4 * Math.max(0, f.y - usual);
    floors.sort((a, b) => score(a) - score(b));
    if (floors.length) return { position: floors[0].toArray(), yaw: this.openYaw(floors[0]), pitch: 0 };
    return { position: [middle.x, all.max.y + 1, middle.z], yaw: 0, pitch: -0.3 };
  }

  /** 朝哪边看得最远，免得一进来就面对墙。 */
  private openYaw(feet: THREE.Vector3): number {
    const eye = feet.clone().setY(feet.y + EYE);
    let best = { yaw: 0, distance: -1 };
    for (let i = 0; i < 16; i++) {
      const yaw = (i * Math.PI) / 8;
      const ahead = new THREE.Vector3(0, 0, -1).applyAxisAngle(UP, yaw);
      const distance = this.cast(eye, ahead, 30)[0]?.distance ?? 30;
      if (distance > best.distance) best = { yaw, distance };
    }
    return best.yaw;
  }

  private blocked(feet: THREE.Vector3, distance: number): boolean {
    const from = feet.clone().setY(feet.y + 1);
    return [[1, 0], [-1, 0], [0, 1], [0, -1]].some(([x, z]) => this.cast(from, new THREE.Vector3(x, 0, z), distance).length > 0);
  }

  // ---------- 站在哪、看哪里 ----------

  get view(): View {
    return { position: this.feet.toArray(), yaw: this.yaw, pitch: this.pitch };
  }

  set view(view: View) {
    this.feet.fromArray(view.position);
    this.yaw = view.yaw;
    this.pitch = view.pitch;
    this.falling = 0;
    this.settled = false;
    this.nearbyAt.set(Infinity, Infinity);
  }

  /** 走到某个位置前。优先回到当初添加它时站的地方。 */
  visit(place: Place) {
    if (place.view) this.view = place.view;
    else this.view = { position: [place.position[0], place.position[1] - EYE, place.position[2] + 1.5], yaw: 0, pitch: 0 };
  }

  /** 走到一个物体前面看它：挑一个最空旷的方向，站在旁边。 */
  look(node: number, at: Vec3) {
    const goal = new THREE.Vector3().fromArray(at);
    const box = new THREE.Box3();
    for (const c of this.colliders) if (c.userData.node === node) box.union(this.boxes.get(c)!);
    const away = Math.min(6, 1.5 + (box.isEmpty() ? 0 : box.getSize(new THREE.Vector3()).length() * 0.6));
    let best = { free: -1, side: new THREE.Vector3(0, 0, 1) };
    for (let i = 0; i < 16; i++) {
      const side = new THREE.Vector3(0, 0, 1).applyAxisAngle(UP, (i * Math.PI) / 8);
      const wall = this.cast(goal, side, away + 0.4, this.colliders, false).find((hit) => hit.object.userData.node !== node);
      const free = wall ? wall.distance - 0.4 : away;
      if (free > best.free) best = { free, side };
    }
    const eye = goal.clone().addScaledVector(best.side, Math.max(0.3, best.free));
    const ground = this.cast(eye, new THREE.Vector3(0, -1, 0), 4, this.colliders)[0];
    const feet = ground ? ground.point.y : eye.y - EYE;
    const down = goal.y - (feet + EYE);
    if (!ground) this.setFlying(true); // 脚下是空的，就飞着看
    this.view = { position: [eye.x, feet, eye.z], yaw: Math.atan2(best.side.x, best.side.z), pitch: THREE.MathUtils.clamp(Math.atan2(down, Math.max(0.3, best.free)), -1.4, 1.4) };
  }

  setFlying(flying: boolean) {
    this.flying = flying;
    this.settled = false;
    this.falling = 0;
    this.onFly(flying);
  }

  get isFlying() {
    return this.flying;
  }

  lockMouse() {
    // 有的浏览器不允许锁定鼠标，失败时还可以拖动鼠标来转头
    Promise.resolve(this.renderer.domElement.requestPointerLock()).catch(() => {});
  }

  // ---------- 光点、高亮 ----------

  /** 显示光点。faint 里的位置用淡一点的光。 */
  setPlaces(places: Place[], faint = new Set<string>()) {
    this.changed = true;
    const sizes = new Map([...this.markers].map(([id, sprite]) => [id, sprite.userData.size as number]));
    for (const sprite of this.markers.values()) {
      sprite.material.dispose();
      sprite.removeFromParent();
    }
    this.markers.clear();
    for (const place of places) {
      const material = new THREE.SpriteMaterial({ map: this.glow, depthWrite: false, toneMapped: false, opacity: faint.has(place.id) ? 0.55 : 1 });
      material.onBeforeCompile = liftGlow;
      const sprite = new THREE.Sprite(material);
      sprite.userData.size = sizes.get(place.id) ?? 0; // 新的光点从小变大
      sprite.position.fromArray(place.position);
      sprite.userData.place = place.id;
      this.markers.set(place.id, sprite);
      this.scene.add(sprite);
    }
  }

  /** 看着它的时候，光点慢慢变大。part 从 0 到 1。 */
  setProgress(place: string, part: number) {
    const sprite = this.markers.get(place);
    if (sprite) sprite.userData.progress = part;
  }

  // ---------- 离得多近、看没看着（给回忆模式用） ----------

  private get eye() {
    return new THREE.Vector3(this.feet.x, this.feet.y + EYE, this.feet.z);
  }

  /** 离一个位置多远；看的方向偏了多少度；正中央对着哪个物体。 */
  measure(place: Place): { distance: number; angle: number; inside: boolean } {
    const radius = place.radius ?? 0;
    const to = new THREE.Vector3().fromArray(place.position).sub(this.eye);
    // 人是竖着的：高度差在身体范围内不算距离，脚边的东西也算“很近”
    const body = new THREE.Vector3(to.x, to.y > 0 ? to.y : Math.min(0, to.y + EYE), to.z).length();
    const ahead = new THREE.Vector3(0, 0, -1).applyEuler(new THREE.Euler(this.pitch, this.yaw, 0, "YXZ"));
    const wide = THREE.MathUtils.radToDeg(Math.atan2(radius, to.length()));
    return {
      distance: Math.max(0, body - radius),
      angle: Math.max(0, THREE.MathUtils.radToDeg(ahead.angleTo(to)) - wide),
      inside: body < radius,
    };
  }

  /** 屏幕正中央对着的物体。 */
  centerNode(): number | null {
    const ahead = new THREE.Vector3(0, 0, -1).applyEuler(new THREE.Euler(this.pitch, this.yaw, 0, "YXZ"));
    return this.cast(this.eye, ahead, Infinity, this.colliders)[0]?.object.userData.node ?? null;
  }

  /** 中间有没有隔着墙。隔壁房间的记忆不应该冒出来。 */
  sees(place: Place): boolean {
    const eye = this.eye;
    const to = new THREE.Vector3().fromArray(place.position).sub(eye);
    const distance = to.length();
    if (distance < 0.1) return true;
    const hit = this.cast(eye, to.normalize(), distance - 0.06, this.colliders)[0];
    if (!hit) return true;
    // 被它自己挡住不算挡住（比如绕到桌子另一边）；但很大的物体可能就是墙，不能这样算
    const box = place.object;
    const longest = box?.box_min && box.box_max ? Math.max(...box.box_max.map((v, i) => v - box.box_min![i])) : Infinity;
    return hit.object.userData.node === box?.node_index && longest < 3;
  }

  /** 一个位置在屏幕上的哪里。在身后时返回 null。 */
  project(position: Vec3): { x: number; y: number } | null {
    const at = new THREE.Vector3().fromArray(position).project(this.camera);
    if (at.z > 1) return null;
    return { x: ((at.x + 1) / 2) * this.container.clientWidth, y: ((1 - at.y) / 2) * this.container.clientHeight };
  }

  showObject(...nodes: (number | null)[]) {
    this.changed = true;
    this.highlight.clear();
    for (const collider of this.colliders.filter((c) => nodes.includes(c.userData.node))) {
      const cover = new THREE.Mesh(collider.geometry, HIGHLIGHT);
      cover.matrixAutoUpdate = false;
      cover.matrix.copy(collider.matrixWorld);
      this.highlight.add(cover);
    }
  }

  showRegion(position: Vec3 | null, radius = 0) {
    this.changed = true;
    this.region.visible = position !== null;
    if (!position) return;
    this.region.position.fromArray(position);
    this.region.scale.setScalar(Math.max(radius, 0.08));
  }

  // ---------- 键盘和鼠标 ----------

  private listen() {
    const signal = this.stopEvents.signal;
    const canvas = this.renderer.domElement;
    const typing = () => document.activeElement?.matches("input, textarea, select") || document.querySelector("dialog[open]");
    addEventListener("keydown", (e) => {
      if (typing() || e.ctrlKey || e.altKey || e.metaKey) return;
      if (e.code === "KeyF" && !e.repeat) this.setFlying(!this.flying);
      if (e.code === "KeyL" && !e.repeat) this.lockMouse();
      if (e.code.startsWith("Arrow") || e.code === "Space") e.preventDefault();
      this.keys.add(e.code);
    }, { signal });
    addEventListener("keyup", (e) => this.keys.delete(e.code), { signal });
    addEventListener("blur", () => this.keys.clear(), { signal });
    document.addEventListener("focusin", () => typing() && this.keys.clear(), { signal });

    let start: { x: number; y: number; moved: boolean } | null = null;
    let dragLock = false; // 这次锁定是拖动引起的，松开就解除；按 L 的锁定不算
    let lockedAt = 0;
    const turn = (x: number, y: number) => {
      // 锁定时浏览器偶尔会报一次假的大位移，刚锁定时最常见。丢掉它，视角才不会猛跳
      if (document.pointerLockElement && Math.hypot(x, y) > (performance.now() - lockedAt < 150 ? 120 : 500)) return;
      this.yaw -= x * 0.003;
      this.pitch = THREE.MathUtils.clamp(this.pitch - y * 0.003, -1.5, 1.5);
    };
    /** 拖动时藏起鼠标，碰到屏幕边也能一直拖。浏览器不让锁定时，照旧拖动。 */
    const lockDrag = async (id: number) => {
      dragLock = true;
      try {
        await canvas.requestPointerLock();
      } catch {
        dragLock = false;
        if (start && !signal.aborted) try { canvas.setPointerCapture(id); } catch { /* 鼠标已经松开 */ }
      }
    };
    document.addEventListener("pointerlockchange", () => {
      lockedAt = performance.now();
      this.pointerMoved = true;
      if (document.pointerLockElement === canvas) {
        if (dragLock && !start) document.exitPointerLock(); // 还没锁好就松开了
      } else {
        dragLock = false;
        start = null; // 按了 Esc 或切走了窗口，这次拖动到此为止
      }
    }, { signal });
    addEventListener("blur", () => (start = null), { signal });
    canvas.addEventListener("pointerdown", (e) => {
      if (e.button !== 0) return;
      (document.activeElement as HTMLElement | null)?.blur();
      start = { x: e.clientX, y: e.clientY, moved: false };
      if (!document.pointerLockElement) canvas.setPointerCapture(e.pointerId);
    }, { signal });
    canvas.addEventListener("pointermove", (e) => {
      if (document.pointerLockElement === canvas) turn(e.movementX, e.movementY);
      else if (!start) {
        this.pointer = this.toScreen(e);
        this.pointerMoved = true;
      } else {
        // 稍微抖一下仍算点击，拖得远才算转头
        if (!start.moved && Math.hypot(e.clientX - start.x, e.clientY - start.y) < 5) return;
        if (!start.moved && e.pointerType === "mouse") void lockDrag(e.pointerId);
        start.moved = true;
        turn(e.movementX, e.movementY);
      }
    }, { signal });
    canvas.addEventListener("pointerleave", () => { this.pointer = null; this.pointerMoved = true; }, { signal });
    canvas.addEventListener("pointercancel", () => (start = null), { signal });
    canvas.addEventListener("pointerup", (e) => {
      const click = start && !start.moved;
      start = null;
      if (dragLock && document.pointerLockElement === canvas) document.exitPointerLock();
      if (!click) return;
      const locked = document.pointerLockElement === canvas; // 锁定时点的是屏幕正中
      if (locked) document.exitPointerLock();
      this.click(locked ? new THREE.Vector2() : this.toScreen(e));
    }, { signal });
  }

  private toScreen(e: PointerEvent) {
    const rect = this.renderer.domElement.getBoundingClientRect();
    return new THREE.Vector2(((e.clientX - rect.left) / rect.width) * 2 - 1, 1 - ((e.clientY - rect.top) / rect.height) * 2);
  }

  /** 鼠标移到光点上时，光点变大一点，并告诉界面。 */
  private hover() {
    let place: string | null = null;
    if (this.pointer && document.pointerLockElement === null) {
      this.ray.setFromCamera(this.pointer, this.camera);
      this.ray.near = 0;
      this.ray.far = Infinity;
      this.ray.firstHitOnly = true;
      const marker = this.ray.intersectObjects([...this.markers.values()], false)[0];
      if (marker) {
        const hit = this.ray.intersectObjects(this.colliders, false)[0];
        if (!hit || marker.distance < hit.distance + marker.object.scale.x) place = marker.object.userData.place;
      }
    }
    if (place === this.hovered) return;
    this.hovered = place;
    this.renderer.domElement.style.cursor = place ? "pointer" : "";
    this.onHover(place);
  }

  private click(at: THREE.Vector2) {
    this.camera.updateMatrixWorld();
    this.ray.setFromCamera(at, this.camera);
    this.ray.near = 0;
    this.ray.far = Infinity;
    this.ray.firstHitOnly = true;
    const hit = this.ray.intersectObjects(this.colliders, false)[0];
    const marker = this.ray.intersectObjects([...this.markers.values()], false)[0];
    // 光点可能有一半陷在物体里，所以放宽一点；墙后面的光点不算
    if (marker && (!hit || marker.distance < hit.distance + marker.object.scale.x)) {
      this.onPlace(marker.object.userData.place);
    } else {
      this.onPick(hit ? { node_index: hit.object.userData.node, position: hit.point.toArray() } : null);
    }
  }

  // ---------- 每一帧 ----------

  private cast(from: THREE.Vector3, direction: THREE.Vector3, far: number, list = this.nearby.length ? this.nearby : this.colliders, first = true) {
    this.ray.set(from, direction);
    this.ray.near = 0;
    this.ray.far = far;
    this.ray.firstHitOnly = first;
    return this.ray.intersectObjects(list, false);
  }

  private frame() {
    const time = performance.now();
    const passed = Math.min((time - this.lastTime) / 1000, 1);
    const seconds = Math.min(passed, 0.1); // 走路用小步，画面卡一下也不会穿墙
    this.lastTime = time;
    if (this.keys.size || !this.settled) this.move(seconds);
    this.onTick(passed);
    if (this.pointerMoved) { this.pointerMoved = false; this.hover(); }
    for (const [id, sprite] of this.markers) {
      // 光点的大小慢慢变过去，变完就不再重画
      const { size, progress = 0 } = sprite.userData;
      const want = 1 + progress + (id === this.hovered ? 0.35 : 0);
      if (size === want) continue;
      sprite.userData.size = Math.abs(want - size) < 0.01 ? want : size + (want - size) * Math.min(1, seconds * 9);
      this.changed = true;
    }
    const now = [this.feet.x, this.feet.y, this.feet.z, this.yaw, this.pitch].join();
    if (!this.changed && now === this.drawn) return;
    this.changed = false;
    this.drawn = now;
    this.camera.position.set(this.feet.x, this.feet.y + EYE, this.feet.z);
    this.camera.rotation.set(this.pitch, this.yaw, 0, "YXZ");
    for (const sprite of this.markers.values()) {
      // 远处的光点放大一点，才看得见
      sprite.scale.setScalar(THREE.MathUtils.clamp(sprite.position.distanceTo(this.camera.position) * 0.07, 0.26, 5) * sprite.userData.size);
    }
    this.renderer.render(this.scene, this.camera);
    this.pointerMoved ||= this.pointer !== null && now !== this.drawnHover; // 人走动时，鼠标下面的东西也变了
    this.drawnHover = now;
    this.onDraw();
  }

  private move(seconds: number) {
    const held = (...codes: string[]) => (codes.some((c) => this.keys.has(c)) ? 1 : 0);
    const heightBefore = this.feet.y;
    this.yaw += (held("ArrowLeft", "KeyQ") - held("ArrowRight", "KeyE")) * seconds * 1.8;
    const forward = held("KeyW", "ArrowUp") - held("KeyS", "ArrowDown");
    const side = held("KeyD") - held("KeyA");
    const speed = held("ShiftLeft", "ShiftRight") ? RUN : WALK;
    const step = new THREE.Vector3(side, 0, -forward);
    if (step.lengthSq()) step.normalize().multiplyScalar(speed * seconds).applyAxisAngle(UP, this.yaw);

    if (this.flying) {
      step.y = (held("Space") - held("KeyC")) * speed * seconds;
      this.feet.add(step);
      this.settled = true;
      return;
    }

    if (this.nearbyAt.distanceTo(new THREE.Vector2(this.feet.x, this.feet.z)) > 1) {
      this.nearbyAt.set(this.feet.x, this.feet.z);
      const { x, z } = this.feet;
      this.nearby = this.colliders.filter((c) => {
        const box = this.boxes.get(c)!;
        return box.min.x < x + 3 && box.max.x > x - 3 && box.min.z < z + 3 && box.max.z > z - 3;
      });
    }
    // 分成小步走，跑得快也不会穿过薄墙；左右和前后分开算，可以贴着墙滑
    const pieces = Math.max(1, Math.ceil(Math.hypot(step.x, step.z) / 0.2));
    for (let i = 0; i < pieces; i++) {
      this.slide("x", step.x / pieces);
      this.slide("z", step.z / pieces);
      this.stand(seconds / pieces);
    }
    this.settled = Math.abs(this.feet.y - heightBefore) < 0.0005 && this.falling === 0;
  }

  private slide(axis: "x" | "z", amount: number) {
    if (!amount) return;
    const direction = new THREE.Vector3();
    direction[axis] = Math.sign(amount);
    const other = axis === "x" ? "z" : "x";
    for (const height of [STEP + 0.05, 1.1, EYE]) {
      for (const offset of [-BODY * 0.8, 0, BODY * 0.8]) {
        const from = this.feet.clone();
        from.y += height;
        from[other] += offset;
        if (this.cast(from, direction, BODY + Math.abs(amount)).length) return;
      }
    }
    this.feet[axis] += amount;
  }

  private stand(seconds: number) {
    const from = this.feet.clone();
    from.y += STEP;
    const ground = this.cast(from, new THREE.Vector3(0, -1, 0), Infinity)[0];
    if (!ground) { this.falling = 0; return; } // 脚下什么都没有（走出模型了），停在原来的高度，不往下掉
    const gap = this.feet.y - ground.point.y;
    if (gap <= STEP) {
      // 上下台阶：平滑地贴到地面
      this.falling = 0;
      this.feet.y -= gap * Math.min(1, seconds * 15);
    } else {
      this.falling += 9.8 * seconds;
      this.feet.y -= Math.min(gap, this.falling * seconds);
    }
  }

  private resize() {
    const { clientWidth: width, clientHeight: height } = this.container;
    if (!width || !height) return;
    this.renderer.setSize(width, height);
    this.changed = true;
    this.camera.aspect = width / height;
    this.camera.updateProjectionMatrix();
  }

  dispose() {
    this.stopEvents.abort();
    this.resizer.disconnect();
    this.renderer.setAnimationLoop(null);
    if (document.pointerLockElement) document.exitPointerLock();
    this.scene.traverse((item) => {
      if (!(item instanceof THREE.Mesh)) return;
      item.geometry.dispose();
      for (const material of [item.material].flat()) {
        for (const value of Object.values(material)) if (value instanceof THREE.Texture) value.dispose();
        material.dispose();
      }
    });
    this.scene.environment?.dispose();
    this.renderer.dispose();
    this.renderer.forceContextLoss();
    this.renderer.domElement.remove();
  }
}

const UP = new THREE.Vector3(0, 1, 0);

const HIGHLIGHT = new THREE.MeshBasicMaterial({
  color: 0xffa726, transparent: true, opacity: 0.45, depthWrite: false,
  polygonOffset: true, polygonOffsetFactor: -2, polygonOffsetUnits: -2, side: THREE.DoubleSide,
});

function normalOf(hit: THREE.Intersection): THREE.Vector3 {
  return hit.face!.normal.clone().transformDirection(hit.object.matrixWorld);
}

/** 光点贴在桌面、墙面上时会被切掉一半。画的时候当它离眼睛近一点（下半边近 30 厘米），就完整了。 */
function liftGlow(shader: { vertexShader: string }) {
  shader.vertexShader = shader.vertexShader.replace("gl_Position = projectionMatrix * mvPosition;", `
    gl_Position = projectionMatrix * mvPosition;
    vec4 lifted = projectionMatrix * vec4(mvPosition.xy, min(mvPosition.z + 0.15 - position.y * 0.3, -0.06), 1.0);
    gl_Position.z = lifted.z / lifted.w * gl_Position.w;`);
}

function glowTexture(): THREE.Texture {
  const canvas = document.createElement("canvas");
  canvas.width = canvas.height = 128;
  const paint = canvas.getContext("2d")!;
  const gradient = paint.createRadialGradient(64, 64, 0, 64, 64, 64);
  // 中间一颗小而亮的光，外面一圈柔和的金色光晕
  gradient.addColorStop(0, "rgba(255,255,246,1)");
  gradient.addColorStop(0.16, "rgba(255,246,214,1)");
  gradient.addColorStop(0.27, "rgba(255,206,104,0.85)");
  gradient.addColorStop(0.5, "rgba(250,182,66,0.32)");
  gradient.addColorStop(1, "rgba(245,165,40,0)");
  paint.fillStyle = gradient;
  paint.fillRect(0, 0, 128, 128);
  const texture = new THREE.CanvasTexture(canvas);
  texture.colorSpace = THREE.SRGBColorSpace;
  return texture;
}
