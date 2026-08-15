import { defineConfig } from 'vite';

export default defineConfig({
  base: './',
  define: {
    __VUE_OPTIONS_API__: true,
    __VUE_PROD_DEVTOOLS__: false,
    __VUE_PROD_HYDRATION_MISMATCH_DETAILS__: false,
  },
  resolve: {
    alias: {
      vue: 'vue/dist/vue.esm-bundler.js',
    },
  },
  build: {
    outDir: 'dist',
    emptyOutDir: true,
    target: 'es2022',
    rolldownOptions: {
      output: {
        codeSplitting: {
          groups: [
            {
              name: 'vue-core',
              test: /node_modules[\\/](@vue|vue|vue-router|pinia)[\\/]/,
              priority: 20,
            },
            {
              name: 'element-plus',
              test: /node_modules[\\/](@element-plus|element-plus)[\\/]/,
              priority: 10,
              maxSize: 350_000,
            },
            {
              name: 'vendor',
              test: /node_modules[\\/]/,
              priority: 1,
              maxSize: 350_000,
            },
          ],
        },
      },
    },
  },
  server: {
    port: 8080,
    strictPort: true,
    proxy: {
      '/api': {
        target: 'http://127.0.0.1:4060',
        changeOrigin: true,
      },
      '/health': {
        target: 'http://127.0.0.1:4060',
        changeOrigin: true,
      },
    },
  },
});
