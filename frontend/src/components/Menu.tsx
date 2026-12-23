import { useEffect, useLayoutEffect, useRef, useState, type ReactNode } from 'react';
import { createPortal } from 'react-dom';

interface Props {
  anchor: HTMLElement;
  onClose: () => void;
  children: ReactNode;
}

export function Menu({ anchor, onClose, children }: Props) {
  const ref = useRef<HTMLDivElement>(null);
  const [position, setPosition] = useState({ left: 0, top: 0 });

  useLayoutEffect(() => {
    const menu = ref.current;
    if (!menu) return;
    const button = anchor.getBoundingClientRect();
    const { width, height } = menu.getBoundingClientRect();
    const below = button.bottom + 4;
    setPosition({
      left: Math.max(8, Math.min(button.right - width, window.innerWidth - width - 8)),
      top: below + height > window.innerHeight - 8 ? Math.max(8, button.top - height - 4) : below,
    });
    menu.querySelector<HTMLElement>('[role="menuitem"]')?.focus();
  }, [anchor]);

  useEffect(() => {
    const onPointerDown = (event: PointerEvent) => {
      const target = event.target as Node;
      if (!ref.current?.contains(target) && !anchor.contains(target)) onClose();
    };
    const onScroll = (event: Event) => {
      if (!ref.current?.contains(event.target as Node)) onClose();
    };
    document.addEventListener('pointerdown', onPointerDown);
    document.addEventListener('scroll', onScroll, true);
    window.addEventListener('resize', onClose);
    return () => {
      document.removeEventListener('pointerdown', onPointerDown);
      document.removeEventListener('scroll', onScroll, true);
      window.removeEventListener('resize', onClose);
    };
  }, [anchor, onClose]);

  const onKeyDown = (event: React.KeyboardEvent) => {
    if (event.key === 'Escape' || event.key === 'Tab') {
      event.preventDefault();
      onClose();
      anchor.focus();
      return;
    }
    const step = event.key === 'ArrowDown' ? 1 : event.key === 'ArrowUp' ? -1 : 0;
    if (!step) return;
    event.preventDefault();
    const items = [...(ref.current?.querySelectorAll<HTMLElement>('[role="menuitem"]') ?? [])];
    const focused = items.indexOf(document.activeElement as HTMLElement);
    items[(focused + step + items.length) % items.length]?.focus();
  };

  return createPortal(
    <div
      ref={ref}
      role="menu"
      style={position}
      onKeyDown={onKeyDown}
      className="pop-in fixed z-40 max-h-[60dvh] w-60 overflow-y-auto rounded-xl border border-line bg-panel p-1 shadow-xl"
    >
      {children}
    </div>,
    document.body,
  );
}

interface ItemProps {
  icon: ReactNode;
  onSelect: () => void;
  children: ReactNode;
}

export function MenuItem({ icon, onSelect, children }: ItemProps) {
  return (
    <button
      type="button"
      role="menuitem"
      onClick={onSelect}
      className="flex min-h-10 w-full items-center gap-3 rounded-lg px-3 text-left text-sm hover:bg-raised"
    >
      <span className="text-mist">{icon}</span>
      <span className="min-w-0 truncate">{children}</span>
    </button>
  );
}
