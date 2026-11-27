import { defineConfig } from 'vitest/config';
import { fileURLToPath } from 'node:url';

export default defineConfig({
  esbuild: { jsx: 'automatic' },
  resolve: { alias: { '@': fileURLToPath(new URL('./src', import.meta.url)), 'hub-client-mse-player': fileURLToPath(new URL('./node_modules/@expo/hub-client/dist/mse-player.mjs', import.meta.url)) } },
  test: { environment: 'jsdom', globals: true, setupFiles: ['./tests/setup.ts'], include: ['tests/**/*.test.{ts,tsx}', 'src/features/**/*.test.{ts,tsx}'] },
});
