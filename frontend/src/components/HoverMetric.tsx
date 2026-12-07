import {
  useEffect,
  useId,
  useRef,
  useState,
  type FocusEvent,
  type MouseEvent,
  type ReactNode,
} from "react";
import { createPortal } from "react-dom";

type HoverOwner = { id: string; dismiss: () => void };

let activeHover: HoverOwner | null = null;

function takeHover(owner: HoverOwner) {
  if (activeHover && activeHover.id !== owner.id) {
    activeHover.dismiss();
  }
  activeHover = owner;
}

function releaseHover(id: string) {
  if (activeHover?.id === id) {
    activeHover = null;
  }
}

function pointerCanHover(): boolean {
  if (typeof window.matchMedia !== "function") {
    return true;
  }
  return window.matchMedia("(hover: hover) and (pointer: fine)").matches;
}

export type HoverTrigger = {
  onMouseEnter: (event: MouseEvent<HTMLElement>) => void;
  onMouseLeave: (event: MouseEvent<HTMLElement>) => void;
  onClick: (event: MouseEvent<HTMLElement>) => void;
  onFocus: (event: FocusEvent<HTMLElement>) => void;
  onBlur: (event: FocusEvent<HTMLElement>) => void;
};

function isRowNavigationTarget(target: HTMLElement): boolean {
  return (
    target.tagName === "TR" ||
    target.tagName === "BUTTON" ||
    Boolean(target.closest("a[href]"))
  );
}

export function useHoverMetric(content: ReactNode) {
  const id = useId();
  const [anchor, setAnchor] = useState<HTMLElement | null>(null);
  const timer = useRef<number | undefined>(undefined);
  const tooltip = useRef<HTMLDivElement>(null);
  const owner = useRef<HoverOwner>({ id, dismiss: () => undefined });

  function dismiss() {
    window.clearTimeout(timer.current);
    setAnchor(null);
    releaseHover(id);
  }

  owner.current = { id, dismiss };

  useEffect(() => () => {
    window.clearTimeout(timer.current);
    releaseHover(id);
  }, [id]);

  useEffect(() => {
    const element = tooltip.current;
    if (!anchor || !element) return;
    const host = anchor;
    const tip = element;

    function position() {
      const rect = host.getBoundingClientRect();
      const { width, height } = tip.getBoundingClientRect();
      const left = Math.max(8, Math.min(rect.left, window.innerWidth - width - 8));
      const top = rect.bottom + height + 14 <= window.innerHeight
        ? rect.bottom + 6
        : Math.max(8, rect.top - height - 6);
      tip.style.left = `${left}px`;
      tip.style.top = `${top}px`;
    }

    function onEscape(event: KeyboardEvent) {
      if (event.key === "Escape") dismiss();
    }

    position();
    window.addEventListener("keydown", onEscape);
    window.addEventListener("resize", position);
    window.addEventListener("scroll", dismiss, true);
    function onPointerDown(event: PointerEvent) {
      if (pointerCanHover()) {
        return;
      }
      const node = event.target;
      if (!(node instanceof Node)) {
        return;
      }
      if (host.contains(node) || tip.contains(node)) {
        return;
      }
      dismiss();
    }
    document.addEventListener("pointerdown", onPointerDown);
    return () => {
      window.removeEventListener("keydown", onEscape);
      window.removeEventListener("resize", position);
      window.removeEventListener("scroll", dismiss, true);
      document.removeEventListener("pointerdown", onPointerDown);
    };
  }, [anchor, content]);

  const trigger = {
      onMouseEnter(event: MouseEvent<HTMLElement>) {
        event.stopPropagation();
        if (!content || !pointerCanHover()) return;
        const target = event.currentTarget;
        takeHover(owner.current);
        window.clearTimeout(timer.current);
        timer.current = window.setTimeout(() => setAnchor(target), 150);
      },
      onMouseLeave(event: MouseEvent<HTMLElement>) {
        event.stopPropagation();
        if (!pointerCanHover()) return;
        dismiss();
      },
      onClick(event: MouseEvent<HTMLElement>) {
        if (!content || pointerCanHover()) return;
        if (isRowNavigationTarget(event.currentTarget)) return;
        event.stopPropagation();
        const target = event.currentTarget;
        if (anchor === target) {
          dismiss();
          return;
        }
        takeHover(owner.current);
        window.clearTimeout(timer.current);
        setAnchor(target);
      },
      onFocus(event: FocusEvent<HTMLElement>) {
        event.stopPropagation();
        if (!content) return;
        takeHover(owner.current);
        window.clearTimeout(timer.current);
        setAnchor(event.currentTarget);
      },
      onBlur(event: FocusEvent<HTMLElement>) {
        event.stopPropagation();
        dismiss();
      },
  };

  return {
    description: content ? { "aria-describedby": id } : {},
    trigger,
    popover: content
      ? createPortal(
          <div ref={tooltip} id={id} role="tooltip" hidden={!anchor} className="hover-metric">
            {content}
          </div>,
          document.body,
        )
      : null,
  };
}

export function mergeHoverTrigger(
  trigger: HoverTrigger,
  extra: { onClick?: (event: MouseEvent<HTMLElement>) => void },
): HoverTrigger {
  return {
    ...trigger,
    onClick(event) {
      trigger.onClick(event);
      extra.onClick?.(event);
    },
  };
}
