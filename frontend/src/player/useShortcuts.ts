import { useEffect } from 'react';
import { useNavigate } from 'react-router-dom';
import { toggleFavorite } from '../lib/queries';
import { useLive } from './live';
import { usePlayer } from './store';

export const SEARCH_INPUT_ID = 'search-input';
const SEEK_STEP = 10;
const VOLUME_STEP = 0.05;

export function useShortcuts(): void {
  const navigate = useNavigate();

  useEffect(() => {
    const onKeyDown = (event: KeyboardEvent) => {
      if (event.defaultPrevented || event.ctrlKey || event.metaKey || event.altKey) return;
      const target = event.target as HTMLElement;
      if (target.closest('input:not([type="range"]), textarea, select, dialog, [role="menu"]')) return;
      if (target.matches('input[type="range"]') && event.key.startsWith('Arrow')) return;
      // Drag handles use the space and arrow keys themselves.
      if (target.closest('[aria-roledescription="sortable"]')) return;
      // The video has its own controls and keys.
      if (target.closest('video')) return;

      const player = usePlayer.getState();
      switch (event.key) {
        case ' ':
          // A focused button keeps its own space key for keyboard users.
          if (target.matches('button:focus-visible, a:focus-visible')) return;
          if (useLive.getState().channel) useLive.getState().toggle();
          else player.toggle();
          break;
        case 'ArrowRight':
          player.seek(player.currentTime + SEEK_STEP);
          break;
        case 'ArrowLeft':
          player.seek(player.currentTime - SEEK_STEP);
          break;
        case 'ArrowUp':
          player.setVolume(player.volume + VOLUME_STEP);
          break;
        case 'ArrowDown':
          player.setVolume(player.volume - VOLUME_STEP);
          break;
        case 'f': {
          const track = player.queue[player.index]?.track;
          if (track) toggleFavorite(track);
          break;
        }
        case '/':
          navigate('/suche');
          requestAnimationFrame(() => document.getElementById(SEARCH_INPUT_ID)?.focus());
          break;
        default:
          return;
      }
      event.preventDefault();
    };
    window.addEventListener('keydown', onKeyDown);
    return () => window.removeEventListener('keydown', onKeyDown);
  }, [navigate]);
}
