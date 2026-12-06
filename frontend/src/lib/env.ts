/* 运行环境判定（构建期无法得知，只能运行时看 location / 父窗口）。 */

/* 是否在飞牛统一网关面（桌面 iframe）里跑：那里外圈已有系统标题栏
   「飞牛字体服务」，页面内的品牌 header 冗余。判据双保险——
   路径带 /app/<name> 前缀（网关不剥前缀）+ 确实被宿主 iframe 包裹。 */
export const isGateway = ((): boolean => {
  if (typeof window === "undefined") return false;
  if (window.location.pathname.startsWith("/app/")) return true;
  try {
    return window.parent !== window;
  } catch {
    return true; // 跨域访问 parent 被拒 = 一定在 iframe 里
  }
})();
