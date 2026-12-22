import { useSyncExternalStore } from 'react';

// Same width as the `lg:` classes.
const wide = window.matchMedia('(min-width: 1024px)');

const subscribe = (onChange: () => void) => {
  wide.addEventListener('change', onChange);
  return () => wide.removeEventListener('change', onChange);
};

/** Whether there is room for the player next to the page instead of below it. */
export const useWideScreen = () => useSyncExternalStore(subscribe, () => wide.matches);
