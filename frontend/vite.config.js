import { fileURLToPath } from "node:url";
import { defineConfig, loadEnv } from "vite";
import vue from "@vitejs/plugin-vue";

const projectRoot = fileURLToPath(new URL("..", import.meta.url));

export default defineConfig(({ mode }) => {
  const env = loadEnv(mode, projectRoot, "AUTO_LISTING_");
  const proxyHeaders = env.AUTO_LISTING_API_KEY
    ? { "X-API-Key": env.AUTO_LISTING_API_KEY }
    : {};

  return {
    plugins: [vue()],
    base: "./",
    define: {
      __VUE_OPTIONS_API__: true,
      __VUE_PROD_DEVTOOLS__: false,
      __VUE_PROD_HYDRATION_MISMATCH_DETAILS__: false,
    },
    build: {
      outDir: "dist",
      emptyOutDir: true,
      target: "es2022",
      rolldownOptions: {
        output: {
          codeSplitting: {
            groups: [
              {
                name: "vue-core",
                test: /node_modules[\\/](@vue|vue|vue-router)[\\/]/,
                priority: 20,
              },
              {
                name: "vendor",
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
        "/api": {
          target: "http://127.0.0.1:4060",
          changeOrigin: true,
          headers: proxyHeaders,
        },
        "/health": {
          target: "http://127.0.0.1:4060",
          changeOrigin: true,
        },
      },
    },
  };
});
