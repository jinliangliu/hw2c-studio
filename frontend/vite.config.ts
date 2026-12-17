import { defineConfig } from 'vite'
import vue from '@vitejs/plugin-vue'

// Backend target for /api during `npm run dev`. Defaults to the deployment
// port (6000, see scripts/deploy_backend.sh); override per shell, e.g.
//   VITE_API_PROXY_TARGET=http://127.0.0.1:6001 npm run dev
const apiTarget = process.env.VITE_API_PROXY_TARGET || 'http://127.0.0.1:6000'

export default defineConfig({
    plugins: [vue()],
    base: '/hw2c-studio/',
    server: {
        port: 5173,
        proxy: {
            '/api': {
                target: apiTarget,
                changeOrigin: true,
            },
        },
    },
})
