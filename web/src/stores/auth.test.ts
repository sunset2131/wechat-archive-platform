import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { createPinia, setActivePinia } from "pinia";
import { AUTH_PASSWORD_ENDPOINT, useAuth } from "./auth";

describe("auth store password change and session clearing", () => {
  beforeEach(() => {
    setActivePinia(createPinia());
    vi.stubGlobal("document", { cookie: "wa_csrf=csrf-token-pwd-1" });
    vi.stubGlobal("window", {
      location: { pathname: "/settings" },
      dispatchEvent: vi.fn(),
    });
  });

  afterEach(() => {
    vi.unstubAllGlobals();
    vi.restoreAllMocks();
  });

  it("calls PUT /api/v1/auth/password with CSRF + Cookie, clears session on 200 {ok:true}, and never calls /auth/logout", async () => {
    const fetchMock = vi.fn<typeof fetch>().mockResolvedValueOnce(
      new Response(JSON.stringify({ ok: true }), {
        status: 200,
        headers: { "Content-Type": "application/json" },
      }),
    );
    vi.stubGlobal("fetch", fetchMock);

    const auth = useAuth();
    auth.user = { id: 1, username: "admin" };
    auth.ready = true;

    const result = await auth.changePassword("CurrentPass!1", "NewStrongPass!2");

    expect(result).toEqual({ ok: true });
    expect(auth.user).toBeNull();
    expect(auth.ready).toBe(true);

    expect(fetchMock).toHaveBeenCalledTimes(1);
    const [url, init] = fetchMock.mock.calls[0];
    expect(url).toBe(`/api/v1${AUTH_PASSWORD_ENDPOINT}`);
    expect(init?.method).toBe("PUT");
    expect(init?.credentials).toBe("include");
    expect((init?.headers as Headers).get("Content-Type")).toBe("application/json");
    expect((init?.headers as Headers).get("X-CSRF-Token")).toBe("csrf-token-pwd-1");
    expect(JSON.parse(String(init?.body))).toEqual({
      current_password: "CurrentPass!1",
      new_password: "NewStrongPass!2",
    });

    // Must never call /auth/logout after server already invalidated sessions
    expect(fetchMock.mock.calls.some(([calledUrl]) => String(calledUrl).includes("/auth/logout"))).toBe(
      false,
    );
  });

  it("preserves current auth.user and propagates backend detail on 400 / 403 / 422 errors", async () => {
    const fetchMock = vi
      .fn<typeof fetch>()
      .mockResolvedValueOnce(
        new Response(JSON.stringify({ detail: "当前密码不正确" }), {
          status: 400,
          headers: { "Content-Type": "application/json" },
        }),
      )
      .mockResolvedValueOnce(
        new Response(JSON.stringify({ detail: "csrf validation failed" }), {
          status: 403,
          headers: { "Content-Type": "application/json" },
        }),
      )
      .mockResolvedValueOnce(
        new Response(
          JSON.stringify({ detail: [{ loc: ["body", "new_password"], msg: "Field required" }] }),
          {
            status: 422,
            headers: { "Content-Type": "application/json" },
          },
        ),
      );
    vi.stubGlobal("fetch", fetchMock);

    const auth = useAuth();
    auth.user = { id: 1, username: "admin" };
    auth.ready = true;

    await expect(auth.changePassword("WrongPass!1", "NewStrongPass!2")).rejects.toMatchObject({
      status: 400,
      message: "当前密码不正确",
    });
    expect(auth.user).toEqual({ id: 1, username: "admin" });

    await expect(auth.changePassword("CurrentPass!1", "NewStrongPass!2")).rejects.toMatchObject({
      status: 403,
      message: "csrf validation failed",
    });
    expect(auth.user).toEqual({ id: 1, username: "admin" });

    await expect(auth.changePassword("CurrentPass!1", "NewStrongPass!2")).rejects.toMatchObject({
      status: 422,
      message: "new_password: Field required",
    });
    expect(auth.user).toEqual({ id: 1, username: "admin" });
  });

  it("dispatches archive:unauthorized and throws 401 when session has already expired", async () => {
    const dispatchEvent = vi.fn();
    vi.stubGlobal("window", {
      location: { pathname: "/settings" },
      dispatchEvent,
    });
    const fetchMock = vi.fn<typeof fetch>().mockResolvedValueOnce(
      new Response(JSON.stringify({ detail: "登录已失效，请重新登录" }), {
        status: 401,
        headers: { "Content-Type": "application/json" },
      }),
    );
    vi.stubGlobal("fetch", fetchMock);

    const auth = useAuth();
    auth.user = { id: 1, username: "admin" };
    auth.ready = true;

    await expect(auth.changePassword("CurrentPass!1", "NewStrongPass!2")).rejects.toMatchObject({
      status: 401,
      message: "UNAUTHORIZED",
    });
    expect(dispatchEvent).toHaveBeenCalledTimes(1);
    expect((dispatchEvent.mock.calls[0][0] as CustomEvent).type).toBe("archive:unauthorized");
  });
});
