import react from '@vitejs/plugin-react'
import { defineConfig } from 'vitest/config'

export default defineConfig(({ mode }) => ({
  plugins: [react()],
  base: mode === 'site' ? './' : '/',
  worker: { format: 'es' },
  // Сборка попадает в пакет Python: один процесс отдаёт и API, и интерфейс.
  // Режим site собирает сайт без сервера, остальные его файлы кладёт scripts/build_site.py.
  build: { outDir: mode === 'site' ? '../build/site' : '../src/objectmap/studio', emptyOutDir: true, assetsInlineLimit: 0, chunkSizeWarningLimit: 800 },
  server: { proxy: { '/api': 'http://127.0.0.1:8000' } },
  test: { include: ['src/**/*.test.ts'] },
}))
