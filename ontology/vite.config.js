import path from "node:path";
import { fileURLToPath } from "node:url";
import { defineConfig } from "vite";

const root = path.dirname(fileURLToPath(import.meta.url));

export default defineConfig({
  server: {
    host: "127.0.0.1",
    port: 5173,
    fs: {
      allow: [root, path.resolve(root, "..")],
    },
    proxy: {
      "/ask": "http://127.0.0.1:8767",
      "/overview": "http://127.0.0.1:8767",
      "/board": "http://127.0.0.1:8767",
      "/race": "http://127.0.0.1:8767",
      "/news": {
        target: "http://127.0.0.1:8767",
        bypass(req) {
          const path = (req.url || "").split("?")[0];
          if (path !== "/news") return req.url;
        },
      },
    },
  },
  build: {
    rollupOptions: {
      input: {
        main: path.resolve(root, "index.html"),
        public: path.resolve(root, "public.html"),
      },
    },
  },
});
