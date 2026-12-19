import { defineConfig, loadEnv } from 'vite'
import path from 'path'
import createVitePlugins from './vite/plugins'

// https://vitejs.dev/config/
export default defineConfig(({ mode }) => {
  const env = loadEnv(mode, process.cwd())
  // 开发代理目标：零依赖 Python 服务（backend/server.py），默认 8000，被占用时服务会顺延到 8001—8029
  const proxyTarget = env.VITE_PROXY_TARGET || 'http://127.0.0.1:8000'

  return {
    // 部署在域名根路径；生产构建由 backend/server.py 直接托管
    base: '/',
    plugins: createVitePlugins(),
    define: {
      __TOKENDANCE_APP_URL__: JSON.stringify(env.VITE_TOKENDANCE_APP_URL || '')
    },
    resolve: {
      // https://cn.vitejs.dev/config/#resolve-alias
      alias: {
        '~': path.resolve(__dirname, './'),
        '@': path.resolve(__dirname, './src')
      },
      // https://cn.vitejs.dev/config/#resolve-extensions
      extensions: ['.mjs', '.js', '.ts', '.jsx', '.tsx', '.json', '.vue']
    },
    build: {
      sourcemap: false,
      outDir: 'dist',
      assetsDir: 'assets',
      chunkSizeWarningLimit: 2000,
      rollupOptions: {
        output: {
          chunkFileNames: 'static/js/[name]-[hash].js',
          entryFileNames: 'static/js/[name]-[hash].js',
          assetFileNames: 'static/[ext]/[name]-[hash].[ext]',
          manualChunks(id) {
            if (!id.includes('node_modules')) return
            if (id.includes('element-plus') || id.includes('@element-plus')) return 'element-plus'
            if (id.includes('echarts') || id.includes('zrender') || id.includes('/resize-detector/')) return 'echarts'
            return 'vendor'
          }
        }
      }
    },
    server: {
      port: 5173,
      host: true,
      open: false,
      proxy: {
        // https://cn.vitejs.dev/config/#server.proxy
        '/api': {
          target: proxyTarget,
          changeOrigin: true,
          // 服务端校验 Origin 与 Host 一致，开发跨端口时改写为代理目标
          configure(proxy) {
            proxy.on('proxyReq', (proxyReq) => {
              if (proxyReq.getHeader('origin')) proxyReq.setHeader('origin', new URL(proxyTarget).origin)
            })
          }
        }
      }
    }
  }
})
