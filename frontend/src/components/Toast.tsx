/* beUI 动画 Toast 的应用级封装：useToast() 全局可用。 */

import { createContext, useContext, type ReactNode } from "react";
import {
  AnimatedToastStack,
  useAnimatedToastStack,
  type ToastInput,
} from "@/components/motion/animated-toast-stack";

const ToastCtx = createContext<(t: ToastInput) => string>(() => "");

export function ToastHost({ children }: { children: ReactNode }) {
  const { toasts, showToast, dismissToast } = useAnimatedToastStack({ limit: 4 });
  return (
    <ToastCtx.Provider value={showToast}>
      {children}
      <AnimatedToastStack
        toasts={toasts}
        onDismiss={dismissToast}
        position="bottom-center"
        placement="fixed"
        labels={{ dismiss: "关闭提示" }}
      />
    </ToastCtx.Provider>
  );
}

export function useToast() {
  return useContext(ToastCtx);
}
