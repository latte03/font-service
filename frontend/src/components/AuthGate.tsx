/* 写操作验证门槛：打开页面即弹（beUI Morphing Modal，placement=center）。
   「只读浏览」跳过 → 字体库/上传可用，写操作与字体管理（browse 全程 token）再弹。
   兜底：关闭后 600ms 强制卸载 modal 子树——motion 退出动画若不结算（部分 webview
   会卡在初始帧），残留 DOM 会带着 token 输入值一起被清掉；正常结算时无感。 */

import { useEffect, useState, useSyncExternalStore } from "react";
import { KeyRound } from "lucide-react";
import { MorphingModal } from "@/components/motion/morphing-modal";
import { Button } from "@/components/motion/button/base";
import { Input } from "@/components/motion/input";
import { auth } from "@/lib/api";

export function AuthGate() {
  const snap = useSyncExternalStore(auth.subscribe, auth.getSnapshot);
  const needAuth = auth.needAuth;
  const [keep, setKeep] = useState(needAuth);

  useEffect(() => {
    if (needAuth) {
      setKeep(true);
      return;
    }
    const t = setTimeout(() => setKeep(false), 600);
    return () => clearTimeout(t);
  }, [needAuth]);

  if (!keep) return null;
  return (
    <MorphingModal
      viewId={needAuth ? "auth" : null}
      onClose={() => auth.close()}
      placement="center"
      ariaLabel="写操作验证"
      labels={{ close: "关闭" }}
      className="w-[min(430px,calc(100vw-40px))] rounded-3xl bg-card p-7"
    >
      <GateBody openKey={snap} />
    </MorphingModal>
  );
}

function GateBody({ openKey }: { openKey: string }) {
  // openKey 变化（重新弹出）时清空输入并聚焦
  useEffect(() => {
    const input = document.getElementById("auth-token") as HTMLInputElement | null;
    if (input && auth.needAuth) {
      input.value = "";
      input.focus();
    }
  }, [openKey]);

  const submit = async () => {
    const input = document.getElementById("auth-token") as HTMLInputElement;
    await auth.submit(input.value.trim());
    input.value = "";
    input.focus();
  };

  return (
    <div>
      <div className="mb-3 flex h-11 w-11 items-center justify-center rounded-2xl bg-accent text-primary">
        <KeyRound className="h-5 w-5" />
      </div>
      <h2 className="text-lg font-semibold">解锁写操作</h2>
      <p className="mt-1.5 text-sm leading-relaxed text-muted-foreground">
        上传、删除、发布、字体管理需要写操作 token；跳过则只读浏览，字体预览不受影响。
      </p>
      <Input
        id="auth-token"
        type="password"
        placeholder="粘贴 token"
        autoComplete="off"
        className="mt-4 font-mono"
        onKeyDown={(e) => {
          if (e.key === "Enter") submit();
        }}
      />
      {auth.err ? <p className="mt-2 text-sm text-destructive">{auth.err}</p> : null}
      <div className="mt-5 flex justify-end gap-2.5">
        <Button variant="secondary" onClick={() => auth.skip()}>
          只读浏览
        </Button>
        <Button variant="primary" onClick={submit}>
          验证并解锁
        </Button>
      </div>
      <p className="mt-4 border-t border-dashed pt-3 text-xs text-muted-foreground">
        token 由应用安装时自动生成，见 <code className="font-mono">@appconf/font-service/token</code>
        ；只读与 CSS 消费不需要 token。
      </p>
    </div>
  );
}
