// The screen's pages, in the order the header offers them. Each has a label at
// `pages.<name>` in the message file.
export const PAGES = ['approvals', 'reconciliation'] as const
export type PageName = (typeof PAGES)[number]
