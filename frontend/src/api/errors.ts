// FastAPI errors: {"detail": "message"} or, for invalid input, a list of issues
export function errorMessage(error: unknown): string {
  if (typeof error === 'object' && error !== null && 'detail' in error) {
    const { detail } = error
    if (typeof detail === 'string') {
      return detail
    }
    if (Array.isArray(detail)) {
      const messages = detail
        .map((issue: unknown) =>
          typeof issue === 'object' && issue !== null && 'msg' in issue
            ? String(issue.msg)
            : null,
        )
        .filter((message) => message !== null)
      if (messages.length > 0) {
        return messages.join('; ')
      }
    }
  }
  if (error instanceof Error) {
    return error.message
  }
  return 'Error inesperado'
}
