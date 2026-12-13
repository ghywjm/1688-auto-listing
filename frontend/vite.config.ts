import { defineConfig, loadEnv } from 'vite'
import react from '@vitejs/plugin-react'
import tailwindcss from '@tailwindcss/vite'

export default defineConfig(({ mode }) => {
  const target = mode === 'e2e' ? 'http://127.0.0.1:14060' : 'http://127.0.0.1:4060'
  const apiKey = mode === 'e2e' ? '' : loadEnv(mode, '..', 'AUTO_LISTING_API_KEY').AUTO_LISTING_API_KEY
  const business = { target, headers: apiKey ? { 'X-API-Key': apiKey } : undefined }
  return {
    plugins: [react(), tailwindcss()],
    server: {
      host: '127.0.0.1', port: 8080, strictPort: true,
      proxy: { '/api/': business, '/workflow/': business, '/callback': target, '/health': target },
    },
  }
})
