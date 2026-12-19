import {defineConfig} from 'vite'
import react from '@vitejs/plugin-react'
import tailwindcss from '@tailwindcss/vite'
export default defineConfig({
 plugins:[react(),tailwindcss()],
 server:{proxy:{'/api':{target:process.env.API_PROXY_TARGET || 'http://127.0.0.1:8000',rewrite:p=>p.replace(/^\/api/,'')}}},
 test:{environment:'jsdom',setupFiles:['./src/test-setup.ts'],maxWorkers:2,testTimeout:15000}
})
