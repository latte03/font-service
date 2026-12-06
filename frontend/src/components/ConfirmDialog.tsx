/* beUI 风格确认弹窗（Morphing Modal，placement=center）：替代原生 confirm()。 */

import { MorphingModal } from "@/components/motion/morphing-modal";
import { Button } from "@/components/motion/button/base";

export function ConfirmDialog({
  open,
  title,
  description,
  confirmText = "确认",
  danger = false,
  onConfirm,
  onClose,
}: {
  open: boolean;
  title: string;
  description?: string;
  confirmText?: string;
  danger?: boolean;
  onConfirm: () => void;
  onClose: () => void;
}) {
  if (!open) return null;
  return (
    <MorphingModal
      viewId={open ? title : null}
      onClose={onClose}
      placement="center"
      ariaLabel={title}
      labels={{ close: "关闭" }}
      className="w-[min(420px,calc(100vw-40px))] rounded-3xl bg-card p-6"
    >
      <h2 className="text-lg font-semibold">{title}</h2>
      {description ? (
        <p className="mt-1.5 text-sm leading-relaxed text-muted-foreground">{description}</p>
      ) : null}
      <div className="mt-5 flex justify-end gap-2.5">
        <Button variant="secondary" onClick={onClose}>
          取消
        </Button>
        <Button
          variant="primary"
          className={
            danger ? "bg-destructive text-destructive-foreground hover:bg-destructive/90" : ""
          }
          onClick={() => {
            onConfirm();
            onClose();
          }}
        >
          {confirmText}
        </Button>
      </div>
    </MorphingModal>
  );
}
