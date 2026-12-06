/* fnOS 应用共享授权的统一入口。
   宿主 iframe（桌面内打开）直调 pickSharedFile；桥不可用/独立浏览器时走系统授权页
   跳转（新窗口），结果经 auth-callback.html postMessage 回传——调用方需监听消息并刷新。
   hostOrigin 来源：桌面 iframe 打开时记录的 ancestorOrigins（App.tsx），
   或网关面自身的系统域（location.port 非 9480 即系统域）。 */

import { TrimApp } from "@trimjs/web-app";
import { randomToken } from "@/lib/clipboard";

export type AuthPickResult =
  | { ok: true; paths: string[] }
  | { ok: false; reason: "cancel" | "denied" | "error" | "pending"; msg: string };

/* 随机 state：crypto.randomUUID 只在安全上下文（HTTPS / localhost）存在，
   飞牛桌面 iframe 走 http://<局域网IP>:5666 是**非安全上下文**，该函数为
   undefined（真机 TypeError）。回退实现见 lib/clipboard.ts 的 randomToken。 */

export async function pickSharedDir(): Promise<AuthPickResult> {
  const sdk = new TrimApp();
  // 环境探测是异步的：isStandaloneWeb 要等 init 完成才可信（真机踩过抢跑）
  await Promise.race([sdk.ready(), new Promise((r) => setTimeout(r, 5000))]).catch(
    () => undefined,
  );
  if (sdk.isWeb === true && sdk.isStandaloneWeb === false) {
    try {
      const r = await sdk.pickSharedFile({ title: "选择授权目录", okText: "确认授权" });
      if (r && r.code !== 0) {
        return { ok: false, reason: "denied", msg: r.msg || "仅管理员可授权" };
      }
      return { ok: true, paths: r?.data ?? [] };
    } catch {
      /* 宿主桥不可用 → 落到授权跳转 */
    }
  }
  const hostOrigin =
    localStorage.getItem("font_service_host_origin") ??
    (location.port === "9480" ? null : location.origin);
  if (!hostOrigin) {
    return {
      ok: false,
      reason: "error",
      msg: "请先从飞牛桌面的应用图标打开一次本应用，再回来授权",
    };
  }
  const state = randomToken();
  localStorage.setItem("font_service_auth_state", state);
  const authUrl =
    `${hostOrigin}/app-auth/pick-shared-file?appName=font-service` +
    `&redirectUri=${encodeURIComponent(new URL("auth-callback.html", location.href).toString())}` +
    `&state=${state}`;
  window.open(authUrl, "_blank", "width=750,height=630");
  return {
    ok: false,
    reason: "pending",
    msg: "请在弹出的授权窗口中完成选择，完成后本页会自动刷新授权状态",
  };
}
