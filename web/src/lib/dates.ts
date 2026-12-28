import { BOOKS_TIME_ZONE, DATE_LOCALE } from './locale'

const booksDay = new Intl.DateTimeFormat(DATE_LOCALE, {
  timeZone: BOOKS_TIME_ZONE,
  day: 'numeric',
  month: 'short',
  year: 'numeric',
})

// The WIB calendar day a moment falls on, e.g. "27 Dec 2026" for 2026-12-26T17:00:00Z.
export function formatBooksDay(isoMoment: string): string {
  return booksDay.format(new Date(isoMoment))
}
