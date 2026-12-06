import { defineConfig } from 'vite'
import react from '@vitejs/plugin-react'
import tailwindcss from '@tailwindcss/vite'

export default defineConfig({
  plugins: [react(), tailwindcss()],
  server: {
    proxy: {
      // Backend serves HTTPS (mkcert cert) so Enable Banking's https-only
      // redirect URL can land on it directly.
      '/api': {
        target: 'https://localhost:3000',
        secure: false,
      },
    },
  },
})
