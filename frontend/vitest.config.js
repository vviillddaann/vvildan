import { defineConfig, mergeConfig } from 'vitest/config'
import viteConfig from './vite.config.js'

export default mergeConfig(viteConfig, defineConfig({
  // A developer's local .env or shell must not change what the tests exercise.
  envDir: false,
  test: {
    env: { VITE_DEV_ENV: '', VITE_API_URL: '' },
    environment: 'jsdom',
    include: ['tests/**/*.test.jsx'],
    setupFiles: './tests/setup.js',
    restoreMocks: true,
    // Whole screens are rendered and typed into, which is slow on a busy CI runner.
    testTimeout: 20000,
  },
}))
