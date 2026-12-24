import '@fontsource-variable/bricolage-grotesque';
import '@fontsource-variable/figtree';
import '@fontsource/montserrat/latin-600.css';
import '@fontsource/montserrat/latin-800.css';
import './index.css';
import './lib/install';
import { QueryClientProvider } from '@tanstack/react-query';
import { StrictMode } from 'react';
import { createRoot } from 'react-dom/client';
import { BrowserRouter, Navigate, Route, Routes } from 'react-router-dom';
import { registerSW } from 'virtual:pwa-register';
import { AuthProvider } from './auth/AuthContext';
import { Layout } from './components/Layout';
import { Toasts } from './components/Status';
import { finishIntro } from './lib/motion';
import { queryClient } from './lib/queries';
import { LoginPage, RegisterPage } from './pages/AccountPages';
import { AdminPage } from './pages/AdminPage';
import { AlbumPage, ArtistPage } from './pages/CatalogPages';
import { InvitePage } from './pages/InvitePage';
import { JamPage } from './pages/JamPage';
import { LivePage } from './pages/LivePage';
import { PlaylistPage, PlaylistsPage } from './pages/PlaylistPages';
import { QueuePage } from './pages/QueuePage';
import { SearchPage } from './pages/SearchPage';
import { SettingsPage } from './pages/SettingsPage';
import { connectMediaSession } from './player/mediaSession';
import { useLive } from './player/live';
import { usePlayer } from './player/store';

// Applying an update reloads the page, so wait until nothing is playing.
const applyUpdate = registerSW({
  onNeedRefresh() {
    const busy = () => {
      const { playing, watching } = useLive.getState();
      return usePlayer.getState().playing || playing || watching;
    };
    if (!busy()) return void applyUpdate();
    const check = () => {
      if (busy()) return;
      unsubscribe.forEach((stop) => stop());
      void applyUpdate();
    };
    const unsubscribe = [usePlayer.subscribe(check), useLive.subscribe(check)];
  },
});
connectMediaSession();

createRoot(document.getElementById('root')!).render(
  <StrictMode>
    <QueryClientProvider client={queryClient}>
      <AuthProvider>
        <BrowserRouter>
          <Routes>
            <Route path="/login" element={<LoginPage />} />
            <Route path="/registrieren" element={<RegisterPage />} />
            <Route path="/einladung" element={<InvitePage />} />
            <Route element={<Layout />}>
              <Route path="/suche" element={<SearchPage />} />
              <Route path="/album/:id" element={<AlbumPage />} />
              <Route path="/interpret/:id" element={<ArtistPage />} />
              <Route path="/playlists" element={<PlaylistsPage />} />
              <Route path="/playlist/:id" element={<PlaylistPage />} />
              <Route path="/live" element={<Navigate to="/live/radio" replace />} />
              <Route path="/live/:kind" element={<LivePage />} />
              <Route path="/jam" element={<JamPage />} />
              <Route path="/jam/:code" element={<JamPage />} />
              <Route path="/warteschlange" element={<QueuePage />} />
              <Route path="/einstellungen" element={<SettingsPage />} />
              <Route path="/admin" element={<AdminPage />} />
              <Route path="*" element={<Navigate to="/suche" replace />} />
            </Route>
          </Routes>
        </BrowserRouter>
        <Toasts />
      </AuthProvider>
    </QueryClientProvider>
  </StrictMode>,
);
finishIntro();
