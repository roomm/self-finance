import { describe, expect, it } from 'vitest'
import {
  addMonths,
  formatDate,
  formatMoney,
  formatMonth,
  formatPercent,
  monthOf,
} from './format'

// Intl separates the amount and the symbol with a non-breaking space
const normalize = (text: string) => text.replace(/\s/g, ' ')

describe('format', () => {
  it('formats decimal strings as euros with grouping', () => {
    expect(normalize(formatMoney('1234.5'))).toBe('1.234,50 €')
    expect(normalize(formatMoney('-45.2'))).toBe('-45,20 €')
  })

  it('formats ratios as percentages', () => {
    expect(normalize(formatPercent('0.256'))).toBe('26 %')
  })

  it('formats calendar dates without shifting the day', () => {
    expect(formatDate('2026-07-01')).toBe('1 jul 2026')
    expect(formatDate(null)).toBe('—')
  })

  it('moves across years when adding months', () => {
    expect(addMonths('2026-01', -1)).toBe('2025-12')
    expect(addMonths('2026-11', 3)).toBe('2027-02')
    expect(monthOf(new Date(2026, 6, 15))).toBe('2026-07')
  })

  it('formats months in Spanish', () => {
    expect(formatMonth('2026-07')).toBe('julio de 2026')
    expect(formatMonth('2026-07', 'short')).toBe('jul 26')
  })
})
