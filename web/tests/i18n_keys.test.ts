// t() takes any string, so a typo in a key would show the key itself on screen. This finds
// every literal key the screen uses and checks the message file has it. Keys built from
// data (`statuses.${status}`) are checked against the lists they come from.
import { readdirSync, readFileSync, statSync } from 'node:fs'
import { join } from 'node:path'
import { describe, expect, it } from 'vitest'
import en from '@/i18n/en'
import { PAGES } from '@/lib/pages'
import { DOCUMENT_KINDS, MISMATCH_KINDS, PAYOUT_STATUSES, ROLES } from '@/lib/schemas'

const SOURCE = join(__dirname, '..', 'src')
const LITERAL_KEY = /(?<![\w$])\$?t\(\s*'([a-zA-Z_.]+)'/g // not emit('select')

function sourceFiles(folder: string): string[] {
  return readdirSync(folder).flatMap((name) => {
    const path = join(folder, name)
    return statSync(path).isDirectory() ? sourceFiles(path) : [path]
  })
}

function hasKey(key: string): boolean {
  let node: unknown = en
  for (const part of key.split('.')) {
    if (typeof node !== 'object' || node === null || !(part in node)) return false
    node = (node as Record<string, unknown>)[part]
  }
  return typeof node === 'string'
}

describe('the message file', () => {
  it('has every key the screen names', () => {
    const keys = sourceFiles(SOURCE).flatMap((file) =>
      [...readFileSync(file, 'utf8').matchAll(LITERAL_KEY)].map((match) => match[1] ?? ''),
    )
    expect(keys.length).toBeGreaterThan(20)
    expect(keys.filter((key) => !hasKey(key))).toEqual([])
  })

  it('names every status, role, document kind, page and mismatch kind', () => {
    const keys = [
      ...PAYOUT_STATUSES.map((status) => `statuses.${status}`),
      ...ROLES.map((role) => `roles.${role}`),
      ...DOCUMENT_KINDS.map((kind) => `documents.kinds.${kind}`),
      ...PAGES.map((name) => `pages.${name}`),
      ...MISMATCH_KINDS.map((kind) => `reconciliation.kinds.${kind}`),
      ...['notApprover', 'drafter', 'flagged', 'notDrafted'].map((blocker) => `decision.blockers.${blocker}`),
    ]
    expect(keys.filter((key) => !hasKey(key))).toEqual([])
  })
})
