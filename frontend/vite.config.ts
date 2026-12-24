import { hostname } from 'node:os';
import react from '@vitejs/plugin-react';
import { defineConfig, loadEnv } from 'vite';
import { VitePWA } from 'vite-plugin-pwa';

// The same .env as the backend, variables of the shell come first.
const env = loadEnv('', '..', '');
const proxy = { '/api': `http://127.0.0.1:${env.API_PORT || 8000}` };

export default defineConfig({
  plugins: [
    react(),
    VitePWA({
      registerType: 'prompt',
      includeAssets: ['icon.svg', 'apple-touch-icon.png'],
      manifest: {
        name: 'Dulidan Music',
        short_name: 'Dulidan',
        description: 'Deine private Musiksammlung',
        lang: 'de',
        id: '/',
        start_url: '/',
        display: 'standalone',
        background_color: '#0e0b14',
        theme_color: '#0e0b14',
        icons: [
          { src: '/icon-192.png', sizes: '192x192', type: 'image/png' },
          { src: '/icon-512.png', sizes: '512x512', type: 'image/png' },
          { src: '/icon-maskable-512.png', sizes: '512x512', type: 'image/png', purpose: 'maskable' },
        ],
      },
      workbox: {
        globPatterns: ['**/*.{js,css,html,svg,png,woff2}'],
        // Only some stations need it, and not without a connection.
        globIgnores: ['**/hls-*.js'],
        navigateFallback: '/index.html',
        // API calls and audio always go to the server.
        navigateFallbackDenylist: [/^\/api\//],
        runtimeCaching: [
          {
            urlPattern: ({ url }) => /(^|\.)(dzcdn\.net|mzstatic\.com|scdn\.co)$/.test(url.hostname),
            handler: 'CacheFirst',
            options: {
              cacheName: 'covers',
              expiration: { maxEntries: 400, maxAgeSeconds: 60 * 60 * 24 * 30 },
              cacheableResponse: { statuses: [0, 200] },
            },
          },
        ],
      },
    }),
  ],
  server: {
    host: env.HOST || '0.0.0.0',
    port: Number(env.DEV_PORT || 5280),
    // IP addresses always work. These are the names under which phones find this machine.
    allowedHosts: ['.ts.net', '.local', hostname().toLowerCase()],
    proxy,
  },
  preview: { proxy },
});
