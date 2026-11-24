/**
 * زرار أكشن أيقوني لصفوف الجداول الإدارية (مستندات/موظفين) — 32px مربع،
 * aria-label + title بدل نص ظاهر عشان الصف يفضل مضغوط. الـdanger بيستخدم
 * ألوان الخطأ في الـhover بس (الحذف مش لازم يصرخ في كل صف).
 *
 * مرفوع لـ/components/ui لأنه بيتكرر في أكتر من feature — قاعدة Design-System
 * بأن أي عنصر UI متكرر يتعرّف مرة واحدة.
 */
export function RowAction({
  label,
  disabled = false,
  danger = false,
  onClick,
  children,
}: {
  label: string;
  disabled?: boolean;
  danger?: boolean;
  onClick: () => void;
  children: React.ReactNode;
}) {
  return (
    <button
      type="button"
      aria-label={label}
      title={label}
      disabled={disabled}
      onClick={onClick}
      className={`flex size-8 items-center justify-center rounded-[var(--radius-sm)] text-muted
        hover:bg-primary-subtle hover:text-foreground focus-visible:outline-2 focus-visible:outline-offset-0
        focus-visible:outline-primary/30 disabled:pointer-events-none disabled:opacity-40
        ${danger ? "hover:bg-error-subtle hover:text-error" : ""}`}
    >
      {children}
    </button>
  );
}
