import { defineConfig } from 'vite';
import react from '@vitejs/plugin-react';

export default defineConfig({
  plugins: [react()],
  server: {
    port: 5173,
    proxy: {
      // Graph API → port 5000
      // Regex key is checked first: context[0] === '^'
      '^/api/graph': {
        target: 'http://127.0.0.1:5000',
        changeOrigin: true,
        secure: false,
      },

      // All other /api/* → port 5001
      // bypass() explicitly prevents /api/graph from being caught here
      '^/api(?!/graph)': {
        target: 'http://127.0.0.1:5001',
        changeOrigin: true,
        secure: false,
      },

      '^/auth': {
        target: 'http://127.0.0.1:5001',
        changeOrigin: true,
        secure: false,
      },
    },
  },
});
