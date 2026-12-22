import { useSyncExternalStore } from 'react';

/** Chrome and Edge offer the installation with this event, other browsers only have a menu. */
interface InstallPrompt extends Event {
  prompt: () => Promise<unknown>;
}

let offer: InstallPrompt | null = null;
const listeners = new Set<() => void>();

function setOffer(next: InstallPrompt | null) {
  offer = next;
  listeners.forEach((listener) => listener());
}

// The event comes once and early, so listen before anything is rendered.
window.addEventListener('beforeinstallprompt', (event) => {
  event.preventDefault();
  setOffer(event as InstallPrompt);
});
window.addEventListener('appinstalled', () => setOffer(null));

/** Opens the installation dialog of the browser, or null where there is none. */
export function useInstall(): (() => void) | null {
  const current = useSyncExternalStore(
    (listener) => {
      listeners.add(listener);
      return () => void listeners.delete(listener);
    },
    () => offer,
  );
  if (!current) return null;
  return () => {
    // Every offer works only once.
    setOffer(null);
    void current.prompt();
  };
}

export const isInstalled = () =>
  matchMedia('(display-mode: standalone)').matches || (navigator as { standalone?: boolean }).standalone === true;
