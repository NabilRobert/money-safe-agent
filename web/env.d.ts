/// <reference types="vite/client" />

interface ImportMetaEnv {
  // The public demo's accounts as JSON (src/lib/demoAccounts.ts); unset outside the demo.
  readonly VITE_DEMO_ACCOUNTS?: string
}

interface ImportMeta {
  readonly env: ImportMetaEnv
}
