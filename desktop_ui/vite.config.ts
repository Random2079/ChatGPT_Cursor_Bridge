import {defineConfig} from 'vite';
export default defineConfig({base:'./', build:{outDir:'dist',rollupOptions:{input:{main:'index.html',mini:'mini.html'},
 output:{entryFileNames:'assets/index-[hash].js',chunkFileNames:'assets/index-[hash].js'}}}});
