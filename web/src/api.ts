import { useEffect, useState } from "react";

export class ApiError extends Error {
  readonly status: number;
  /** The end of the problem's `type`, e.g. "daily_limit_reached"; undefined if there is none
   * (CloudFront's own errors are HTML). */
  readonly code?: string;

  constructor(status: number, code?: string) {
    super(`The API answered with status ${status}`);
    this.status = status;
    this.code = code;
  }
}

async function errorFrom(response: Response): Promise<ApiError> {
  const problem = await response.json().catch(() => undefined);
  const type: unknown = problem?.type;
  return new ApiError(
    response.status,
    typeof type === "string" ? type.split(":").at(-1) : undefined,
  );
}

/** A signal that aborts when either one does. AbortSignal.any is missing before Safari 17.4. */
function eitherSignal(a: AbortSignal, b: AbortSignal): AbortSignal {
  if (typeof AbortSignal.any === "function") return AbortSignal.any([a, b]);
  const controller = new AbortController();
  for (const signal of [a, b]) {
    if (signal.aborted) {
      controller.abort(signal.reason);
      break;
    }
    signal.addEventListener("abort", () => controller.abort(signal.reason), { once: true });
  }
  return controller.signal;
}

export async function getJson<T>(path: string, signal: AbortSignal): Promise<T> {
  const response = await fetch(path, {
    signal: eitherSignal(signal, AbortSignal.timeout(10_000)),
  });
  if (!response.ok) throw await errorFrom(response);
  return (await response.json()) as T;
}

/** Sends a change. Resolves with the JSON answer, or undefined for 204 No Content. Gives up
 * after `timeout` ms, or when `signal` aborts. */
export async function sendJson<T = undefined>(
  method: "POST" | "PUT" | "DELETE",
  path: string,
  body?: unknown,
  { timeout = 10_000, signal }: { timeout?: number; signal?: AbortSignal } = {},
): Promise<T> {
  const response = await fetch(path, {
    method,
    headers: body === undefined ? {} : { "Content-Type": "application/json" },
    body: body === undefined ? undefined : JSON.stringify(body),
    signal: signal
      ? eitherSignal(signal, AbortSignal.timeout(timeout))
      : AbortSignal.timeout(timeout),
  });
  if (!response.ok) throw await errorFrom(response);
  return (response.status === 204 ? undefined : await response.json()) as T;
}

type Result<T> = { data?: T; error?: unknown };

/** Loads a path; null loads nothing. Neither data nor error is set while it is loading. */
export function useApi<T>(
  path: string | null,
): Result<T> & { retried: boolean; retry: () => void } {
  const [attempt, setAttempt] = useState(0);
  const request = `${attempt} ${path}`;
  const [result, setResult] = useState<Result<T> & { request?: string }>({});

  useEffect(() => {
    if (path === null) return;
    const controller = new AbortController();
    getJson<T>(path, controller.signal).then(
      (data) => setResult({ request, data }),
      (error: unknown) => {
        if (!controller.signal.aborted) setResult({ request, error });
      },
    );
    return () => controller.abort();
  }, [path, request]);

  const current = result.request === request ? result : {};
  return {
    data: current.data,
    error: current.error,
    retried: attempt > 0,
    retry: () => setAttempt((n) => n + 1),
  };
}
