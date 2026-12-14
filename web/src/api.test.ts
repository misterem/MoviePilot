import { afterEach, expect, test, vi } from "vitest";
import { getJson, sendJson } from "./api";

// Safari before 17.4 has no AbortSignal.any: requests must still work there.
const realAny = Object.getOwnPropertyDescriptor(AbortSignal, "any");

afterEach(() => {
  vi.unstubAllGlobals();
  if (realAny) Object.defineProperty(AbortSignal, "any", realAny);
});

function withoutAbortSignalAny() {
  Object.defineProperty(AbortSignal, "any", { value: undefined, configurable: true, writable: true });
}

function fetchAnswering(body: unknown, status = 200) {
  const fetchMock = vi.fn<typeof fetch>(
    async () => new Response(JSON.stringify(body), { status }),
  );
  vi.stubGlobal("fetch", fetchMock);
  return fetchMock;
}

test("getJson works without AbortSignal.any", async () => {
  withoutAbortSignalAny();
  fetchAnswering({ google_client_id: "client-id" });

  await expect(getJson("/api/users-ratings/auth/config", new AbortController().signal)).resolves.toEqual({
    google_client_id: "client-id",
  });
});

test("sendJson works without AbortSignal.any", async () => {
  withoutAbortSignalAny();
  fetchAnswering({ ok: true });

  await expect(
    sendJson("POST", "/api/x", { a: 1 }, { signal: new AbortController().signal }),
  ).resolves.toEqual({ ok: true });
});

test("without AbortSignal.any, aborting the caller's signal still aborts the request", async () => {
  withoutAbortSignalAny();
  const fetchMock = fetchAnswering({});
  const controller = new AbortController();

  await getJson("/api/x", controller.signal);
  const sent = fetchMock.mock.calls[0][1]?.signal as AbortSignal;
  expect(sent.aborted).toBe(false);
  controller.abort();
  expect(sent.aborted).toBe(true);
});
