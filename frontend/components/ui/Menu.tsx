"use client";

import { useCallback, useEffect, useId, useRef, useState } from "react";
import { createPortal } from "react-dom";

import { MoreIcon } from "@/components/ui/icons";
import { cn } from "@/lib/utils";

export type MenuAction = {
  id: string;
  label: string;
  icon?: React.ReactNode;
  danger?: boolean;
  disabled?: boolean;
  onSelect: () => void;
};

type MenuProps = {
  actions: MenuAction[];
  /** اسم القائمة للـscreen readers (زي "Actions for …"). */
  label: string;
  className?: string;
  triggerClassName?: string;
};

type MenuPosition = {
  left: number;
  width: number;
  top?: number;
  bottom?: number;
};

const MENU_WIDTH = 192;
const VIEWPORT_MARGIN = 8;
const TRIGGER_GAP = 4;
const ITEM_HEIGHT = 44;

/**
 * Action menu مشترك (Design-System: Menu) — زرار 3 نقط بيفتح role="menu"
 * في portal على body (مش جوه الـsidebar عشان الـtransform/overflow مايقصّوهوش).
 * أسهم/Home/End بيتنقلوا بين العناصر، Escape/Tab بيرجّعوا الـfocus للزرار.
 */
export function Menu({ actions, label, className = "", triggerClassName = "" }: MenuProps) {
  const menuId = useId();
  const triggerId = useId();
  const rootRef = useRef<HTMLDivElement>(null);
  const triggerRef = useRef<HTMLButtonElement>(null);
  const menuRef = useRef<HTMLDivElement>(null);
  const itemRefs = useRef<Array<HTMLButtonElement | null>>([]);
  const [open, setOpen] = useState(false);
  const [activeIndex, setActiveIndex] = useState(0);
  const [position, setPosition] = useState<MenuPosition | null>(null);

  const measurePosition = useCallback((): MenuPosition => {
    const rect = triggerRef.current!.getBoundingClientRect();
    const width = Math.min(MENU_WIDTH, window.innerWidth - VIEWPORT_MARGIN * 2);
    const isRtl = getComputedStyle(triggerRef.current!).direction === "rtl";
    const preferredLeft = isRtl ? rect.left : rect.right - width;
    const left = Math.min(
      Math.max(VIEWPORT_MARGIN, preferredLeft),
      Math.max(VIEWPORT_MARGIN, window.innerWidth - width - VIEWPORT_MARGIN)
    );
    const estimatedHeight = actions.length * ITEM_HEIGHT + 8;
    const spaceBelow = window.innerHeight - rect.bottom;
    const spaceAbove = rect.top;
    const openUpward = spaceBelow < estimatedHeight && spaceAbove > spaceBelow;
    return openUpward
      ? { left, width, bottom: window.innerHeight - rect.top + TRIGGER_GAP }
      : { left, width, top: rect.bottom + TRIGGER_GAP };
  }, [actions.length]);

  const closeMenu = useCallback((restoreFocus = false) => {
    setOpen(false);
    if (restoreFocus) triggerRef.current?.focus();
  }, []);

  function openMenu() {
    const firstEnabled = actions.findIndex((action) => !action.disabled);
    setActiveIndex(firstEnabled === -1 ? 0 : firstEnabled);
    setPosition(measurePosition());
    setOpen(true);
  }

  useEffect(() => {
    if (!open) return;
    function reposition() {
      setPosition(measurePosition());
    }
    document.addEventListener("scroll", reposition, true);
    window.addEventListener("resize", reposition);
    return () => {
      document.removeEventListener("scroll", reposition, true);
      window.removeEventListener("resize", reposition);
    };
  }, [open, measurePosition]);

  useEffect(() => {
    if (!open) return;
    function handlePointerDown(event: PointerEvent) {
      const target = event.target as Node;
      if (rootRef.current?.contains(target) || menuRef.current?.contains(target)) return;
      setOpen(false);
    }
    document.addEventListener("pointerdown", handlePointerDown);
    return () => document.removeEventListener("pointerdown", handlePointerDown);
  }, [open]);

  useEffect(() => {
    if (!open) return;
    const activeItem = itemRefs.current[activeIndex];
    if (activeItem && !activeItem.disabled) activeItem.focus();
    else menuRef.current?.focus();
  }, [open, activeIndex]);

  function moveActive(step: 1 | -1) {
    const enabled = actions
      .map((action, index) => (action.disabled ? -1 : index))
      .filter((index) => index !== -1);
    if (enabled.length === 0) return;
    const current = enabled.indexOf(activeIndex);
    const next = current === -1 ? 0 : (current + step + enabled.length) % enabled.length;
    setActiveIndex(enabled[next]);
  }

  function handleTriggerKeyDown(event: React.KeyboardEvent<HTMLButtonElement>) {
    if (!open) {
      if (event.key === "ArrowDown" || event.key === "ArrowUp") {
        event.preventDefault();
        openMenu();
      }
      return;
    }
    if (event.key === "Escape") {
      event.preventDefault();
      closeMenu(true);
    }
  }

  function handleMenuKeyDown(event: React.KeyboardEvent<HTMLDivElement>) {
    if (event.key === "ArrowDown") {
      event.preventDefault();
      moveActive(1);
    } else if (event.key === "ArrowUp") {
      event.preventDefault();
      moveActive(-1);
    } else if (event.key === "Home") {
      event.preventDefault();
      const first = actions.findIndex((action) => !action.disabled);
      if (first !== -1) setActiveIndex(first);
    } else if (event.key === "End") {
      event.preventDefault();
      const last = actions.reduce(
        (found, action, index) => (action.disabled ? found : index),
        -1
      );
      if (last !== -1) setActiveIndex(last);
    } else if (event.key === "Escape") {
      event.preventDefault();
      closeMenu(true);
    } else if (event.key === "Tab") {
      closeMenu(true);
    }
  }

  function selectAction(action: MenuAction) {
    if (action.disabled) return;
    setOpen(false);
    triggerRef.current?.focus();
    action.onSelect();
  }

  return (
    <div ref={rootRef} className={cn("inline-flex", className)}>
      <button
        ref={triggerRef}
        id={triggerId}
        type="button"
        aria-haspopup="menu"
        aria-expanded={open}
        aria-controls={menuId}
        aria-label={label}
        title={label}
        onClick={() => {
          if (open) setOpen(false);
          else openMenu();
        }}
        onKeyDown={handleTriggerKeyDown}
        style={open ? { opacity: 1 } : undefined}
        className={cn(
          "flex size-9 items-center justify-center rounded-[var(--radius-md)] text-muted transition-colors",
          "hover:bg-primary-subtle hover:text-foreground",
          "focus-visible:outline-2 focus-visible:outline-offset-0 focus-visible:outline-primary/30",
          "max-md:size-10",
          triggerClassName
        )}
      >
        <MoreIcon />
      </button>

      {open && position
        ? createPortal(
            <div
              ref={menuRef}
              id={menuId}
              role="menu"
              aria-labelledby={triggerId}
              tabIndex={-1}
              style={{
                position: "fixed",
                left: position.left,
                width: position.width,
                top: position.top,
                bottom: position.bottom,
              }}
              onKeyDown={handleMenuKeyDown}
              className="z-50 flex flex-col gap-0.5 rounded-[var(--radius-md)] border border-border bg-surface p-1 shadow-lg outline-none"
            >
              {actions.map((action, index) => (
                <button
                  key={action.id}
                  ref={(element) => {
                    itemRefs.current[index] = element;
                  }}
                  type="button"
                  role="menuitem"
                  tabIndex={-1}
                  disabled={action.disabled}
                  onClick={() => selectAction(action)}
                  className={cn(
                    "flex min-h-10 w-full items-center gap-2 rounded-[var(--radius-sm)] px-3 text-start text-sm transition-colors",
                    "focus-visible:outline-2 focus-visible:outline-offset-[-2px]",
                    action.danger
                      ? "text-error hover:bg-error-subtle focus-visible:bg-error-subtle focus-visible:outline-error/40"
                      : "text-foreground hover:bg-primary-subtle focus-visible:bg-primary-subtle focus-visible:outline-primary/40",
                    action.disabled ? "pointer-events-none opacity-50" : ""
                  )}
                >
                  {action.icon ? (
                    <span
                      aria-hidden="true"
                      className="flex size-4 shrink-0 items-center justify-center"
                    >
                      {action.icon}
                    </span>
                  ) : null}
                  <span className="min-w-0 flex-1 truncate">{action.label}</span>
                </button>
              ))}
            </div>,
            document.body
          )
        : null}
    </div>
  );
}
