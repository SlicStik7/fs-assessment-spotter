import tailwindcss from '@tailwindcss/vite'
import react from '@vitejs/plugin-react'
import { defineConfig } from 'vitest/config'

// https://vite.dev/config/
export default defineConfig({
  plugins: [react(), tailwindcss()],
  // Pre-bundle these together so the app and react-map-gl share one maplibre-gl (see RouteMap.tsx).
  optimizeDeps: { include: ['maplibre-gl', 'react-map-gl/maplibre'] },
  // maplibre-gl alone is about 1.1 MB (310 KB gzipped); it is loaded lazily as its own chunk.
  build: { chunkSizeWarningLimit: 1200 },
  test: {
    // A fixed zone, so local-time helpers give the same results on every machine.
    env: { TZ: 'America/Denver' },
  },
})
