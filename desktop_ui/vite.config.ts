import {defineConfig} from 'vite';

export default defineConfig({
 base:'./',
 build:{
  outDir:'dist',
  cssCodeSplit:true,
  rollupOptions:{
   input:{main:'index.html',mini:'mini.html'},
   output:{
    entryFileNames:chunk=>chunk.name==='mini'?'assets/mini-[hash].js':'assets/index-[hash].js',
    chunkFileNames:'assets/chunk-[hash].js',
    assetFileNames:asset=>{
     const name=asset.name||'';
     if(name.endsWith('.css')){
      if(name.includes('mini'))return 'assets/mini-[hash][extname]';
      return 'assets/main-[hash][extname]';
     }
     return 'assets/[name]-[hash][extname]';
    },
   },
  },
 },
});
