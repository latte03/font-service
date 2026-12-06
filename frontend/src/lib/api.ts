/* 服务端 API 访问 + 写操作 token 状态（useSyncExternalStore 可订阅）。
   401（非 auth 路径）自动弹验证门槛——与后端 routes_browse 的全程 token 红线配套。 */

const TOKEN_KEY = "font_service_token";

export class ApiError extends Error {
  status: number;
  code: string;
  constructor(status: number, code: string, message: string) {
    super(message);
    this.status = status;
    this.code = code;
  }
}

type Listener = () => void;
const listeners = new Set<Listener>();

function emit() {
  listeners.forEach((l) => l());
}

export const auth = {
  token: localStorage.getItem(TOKEN_KEY) ?? "",
  unlocked: false,
  needAuth: false,
  err: "",
  subscribe(l: Listener) {
    listeners.add(l);
    return () => listeners.delete(l);
  },
  getSnapshot() {
    return `${auth.unlocked}|${auth.needAuth}|${auth.err}`;
  },
  async validate(t: string): Promise<boolean> {
    if (!t) return false;
    try {
      const r = await fetch("api/v1/auth/check", {
        headers: { Authorization: `Bearer ${t}` },
      });
      return r.ok;
    } catch {
      return false;
    }
  },
  /** 启动门槛：localStorage 里已有有效 token → 直接解锁，否则弹窗。 */
  async boot() {
    auth.unlocked = await auth.validate(auth.token);
    if (!auth.unlocked) auth.open();
    emit();
  },
  open() {
    auth.needAuth = true;
    auth.err = "";
    emit();
  },
  close() {
    auth.needAuth = false;
    emit();
  },
  skip() {
    auth.unlocked = false;
    auth.close();
    emit();
  },
  async submit(t: string) {
    if (!(await auth.validate(t))) {
      auth.err = "token 不正确，或已在应用设置页轮换";
      emit();
      return;
    }
    auth.token = t;
    localStorage.setItem(TOKEN_KEY, t);
    auth.unlocked = true;
    auth.close();
    emit();
  },
};

export async function api(path: string, opts: RequestInit = {}): Promise<any> {
  const headers = new Headers(opts.headers);
  if (auth.token) headers.set("Authorization", `Bearer ${auth.token}`);
  const res = await fetch(path, { ...opts, headers });
  if (res.status === 401 && !path.toLowerCase().startsWith("api/v1/auth")) {
    auth.unlocked = false;
    auth.open();
    throw new ApiError(401, "unauthorized", "写操作需要 token");
  }
  const body = await res.json().catch(() => ({}));
  if (!res.ok)
    throw new ApiError(
      res.status,
      body.code ?? `http_${res.status}`,
      body.message ?? `HTTP ${res.status}`,
    );
  return body;
}

export function fmtSize(n: number): string {
  if (n >= 1048576) return `${(n / 1048576).toFixed(1)} MB`;
  if (n >= 1024) return `${(n / 1024).toFixed(1)} KB`;
  return `${n} B`;
}
