// The public demo's accounts (D25, D31), listed on the sign-in page so a visitor can play
// both roles. They come from VITE_DEMO_ACCOUNTS at build time: the same DEMO_ACCOUNTS JSON
// the demo seed creates the users from (docgen/demo.py). Unset, as in any build that is
// not the demo, the list is empty and the sign-in page shows only the form.
import { z } from 'zod'
import { ROLES } from '@/lib/schemas'

const demoAccountSchema = z.object({
  username: z.string().min(1),
  display_name: z.string().min(1),
  role: z.enum(ROLES),
  password: z.string().min(1),
})
export type DemoAccount = z.infer<typeof demoAccountSchema>

export function parseDemoAccounts(raw: string | undefined): DemoAccount[] {
  if (!raw) return []
  try {
    return z.array(demoAccountSchema).parse(JSON.parse(raw))
  } catch (failure) {
    // A broken list must not stop people signing in, so the form still shows without it.
    console.error('VITE_DEMO_ACCOUNTS is not a valid account list: fix DEMO_ACCOUNTS (.env.example).', failure)
    return []
  }
}

export const DEMO_ACCOUNTS = parseDemoAccounts(import.meta.env.VITE_DEMO_ACCOUNTS)
