/* 品牌标：几何 A（与 fpk 图标同源），品牌蓝 #2568ED。 */

export function BrandMark({ className = "h-9 w-9" }: { className?: string }) {
  return (
    <svg className={className} viewBox="0 0 512 512" aria-hidden="true">
      <rect width="512" height="512" rx="112" fill="#2568ED" />
      <polygon points="256,100 392,420 318,420 256,262 194,420 120,420" fill="#fff" />
      <polygon points="256,196 306,352 206,352" fill="#2568ED" />
      <rect x="166" y="330" width="180" height="42" fill="#fff" />
    </svg>
  );
}
