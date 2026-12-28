// The one place the screen's money format is set: whole rupiah, written the Indonesian way
// (Rp 10.900.000). The API sends money as integer rupiah (docs/api.md, "Conventions").
export const MONEY_LOCALE = 'id-ID'
export const MONEY_CURRENCY = 'IDR'

// Dates are written for the English text (27 Dec 2026), on the Jakarta calendar: the books
// close by the WIB day, and a reconciliation run checks one WIB day (D33).
export const DATE_LOCALE = 'en-GB'
export const BOOKS_TIME_ZONE = 'Asia/Jakarta'
