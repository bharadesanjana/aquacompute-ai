import { cwd } from 'node:process'
import react from '@vitejs/plugin-react'
import { defineConfig, loadEnv } from 'vite'

// https://vite.dev/config/
export default defineConfig(({ mode }) => {
  const { AQUA_API_PROXY_TARGET } = loadEnv(mode, cwd(), 'AQUA_API_PROXY_TARGET')
  return {
    plugins: [react()],
    server: {
      proxy: {
        '/api': {
          target: AQUA_API_PROXY_TARGET || 'http://127.0.0.1:8000',
          changeOrigin: true,
        },
      },
    },
  }
})
