/* 独立浏览器授权跳转的回调页：解析结果 → 校验 state → postMessage 通知原页面 → 自关。
   官方口径见 开放 API「调用方式 · 处理授权回调」。 */

import { TrimApp } from "@trimjs/web-app";

const sdk = new TrimApp();
const result = sdk.parseAppAuthCallback(window.location.href) as {
  status?: "success" | "cancel" | "error";
  state?: string;
  error?: string;
  method?: string;
};

const el = document.getElementById("msg")!;
const expected = localStorage.getItem("font_service_auth_state");
localStorage.removeItem("font_service_auth_state");

if (expected && result.state && result.state !== expected) {
  el.textContent = "state 校验失败：授权结果可能来自过期请求，请回到字体服务页面重新发起。";
} else if (window.opener && !window.opener.closed) {
  window.opener.postMessage(
    { type: "font-service:auth-result", result },
    window.location.origin,
  );
  el.textContent =
    result.status === "success"
      ? "授权完成，已通知字体服务页面，本窗口即将关闭。"
      : "授权未完成，可关闭本窗口回到字体服务页面。";
  setTimeout(() => window.close(), 1200);
} else {
  el.textContent = "授权流程已结束，请回到字体服务页面点击「刷新授权状态」。";
}
