/* 非安全上下文兼容工具。
   飞牛桌面 iframe 常以 http://<局域网IP>:5666 打开——**非安全上下文**，
   crypto.randomUUID 与 navigator.clipboard 都不存在（真机踩过
   TypeError: crypto.randomUUID is not a function）。这里给统一回退。 */

/* 随机串（授权 state 等，只需不可猜，不需密码学强度）。
   优先 getRandomValues（非安全上下文也提供），最后退化为时间戳+随机数。 */
export function randomToken(bytes = 16): string {
  const c = globalThis.crypto;
  if (c?.getRandomValues) {
    const buf = new Uint8Array(bytes);
    c.getRandomValues(buf);
    return Array.from(buf, (b) => b.toString(16).padStart(2, "0")).join("");
  }
  return `${Date.now().toString(36)}${Math.random().toString(36).slice(2, 10)}`;
}

/* 复制到剪贴板：clipboard API 不可用时退到隐藏 textarea + execCommand。
   返回是否成功（调用方据此决定 toast 文案，别假报成功）。 */
export async function copyText(text: string): Promise<boolean> {
  try {
    if (navigator.clipboard?.writeText) {
      await navigator.clipboard.writeText(text);
      return true;
    }
  } catch {
    /* 落到下面的兜底 */
  }
  try {
    const ta = document.createElement("textarea");
    ta.value = text;
    // 放屏幕外，避免滚动跳动；readOnly 防移动端弹键盘
    ta.setAttribute("readonly", "");
    ta.style.cssText = "position:fixed;top:-9999px;opacity:0";
    document.body.appendChild(ta);
    ta.select();
    ta.setSelectionRange(0, ta.value.length);
    const ok = document.execCommand("copy");
    document.body.removeChild(ta);
    return ok;
  } catch {
    return false;
  }
}
