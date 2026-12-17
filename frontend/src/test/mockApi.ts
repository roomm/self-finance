// A fake backend for openapi-fetch: routes 'METHOD /path/{param}' to handlers
export interface ApiCall {
  method: string
  path: string
  query: URLSearchParams
  body: unknown
}

export class Reply {
  readonly status: number
  readonly body: unknown

  constructor(status: number, body?: unknown) {
    this.status = status
    this.body = body
  }
}

export type Handler = unknown | ((call: ApiCall) => unknown)
export type Handlers = Record<string, Handler>

function routePattern(route: string): { method: string; path: RegExp } {
  const [method, path] = route.split(' ')
  const pattern = path.replace(/\{[^}]+\}/g, '[^/]+')
  return { method, path: new RegExp(`^${pattern}$`) }
}

function jsonResponse(status: number, body: unknown): Response {
  if (body === undefined) {
    return new Response(null, { status })
  }
  return new Response(JSON.stringify(body), {
    status,
    headers: { 'Content-Type': 'application/json' },
  })
}

export function mockApi(handlers: Handlers) {
  const routes = Object.entries(handlers).map(([route, handler]) => ({
    ...routePattern(route),
    handler,
  }))
  const calls: ApiCall[] = []

  async function fetch(request: Request): Promise<Response> {
    const url = new URL(request.url)
    const text = await request.text()
    const call: ApiCall = {
      method: request.method,
      path: url.pathname,
      query: url.searchParams,
      body: text ? JSON.parse(text) : undefined,
    }
    calls.push(call)
    const route = routes.find(
      ({ method, path }) => method === call.method && path.test(call.path),
    )
    if (route === undefined) {
      return jsonResponse(404, {
        detail: `Not mocked: ${call.method} ${call.path}`,
      })
    }
    const result =
      typeof route.handler === 'function'
        ? await route.handler(call)
        : route.handler
    if (result instanceof Reply) {
      return jsonResponse(result.status, result.body)
    }
    return jsonResponse(200, result)
  }

  // Calls to one route, e.g. callsTo('PUT /api/rules/{rule_id}')
  function callsTo(route: string): ApiCall[] {
    const { method, path } = routePattern(route)
    return calls.filter(
      (call) => call.method === method && path.test(call.path),
    )
  }

  return { fetch, calls, callsTo }
}
