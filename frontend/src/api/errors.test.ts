import { describe, expect, it } from 'vitest'
import { errorMessage } from './errors'

describe('errorMessage', () => {
  it('reads string details', () => {
    expect(errorMessage({ detail: 'Category not found' })).toBe(
      'Category not found',
    )
  })

  it('joins validation issues', () => {
    const error = {
      detail: [
        { loc: ['body', 'name'], msg: 'Field required', type: 'missing' },
        { loc: ['body', 'kind'], msg: 'Invalid kind', type: 'enum' },
      ],
    }
    expect(errorMessage(error)).toBe('Field required; Invalid kind')
  })

  it('falls back to the error message or a generic text', () => {
    expect(errorMessage(new TypeError('Failed to fetch'))).toBe(
      'Failed to fetch',
    )
    expect(errorMessage(null)).toBe('Error inesperado')
  })
})
