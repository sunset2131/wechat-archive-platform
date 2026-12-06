import { readFileSync } from "node:fs";
import { afterEach, describe, expect, it, vi } from "vitest";
import type { ApiError } from "./api";
import {
  PASSWORD_CHANGED_TOAST_DETAIL,
  PASSWORD_CHANGED_TOAST_TITLE,
  classifyPasswordChangeError,
  completePasswordChangeRedirect,
  isForbiddenPlaceholderPassword,
  passwordCharCount,
  passwordUtf8ByteLength,
  usePasswordChange,
  validatePasswordChangeInput,
} from "./passwordChange";

function deferred<T>() {
  let resolve!: (value: T) => void;
  let reject!: (reason?: unknown) => void;
  const promise = new Promise<T>((res, rej) => {
    resolve = res;
    reject = rej;
  });
  return { promise, resolve, reject };
}

function makeApiError(message: string, status?: number): ApiError {
  const err: ApiError = new Error(message);
  if (status !== undefined) err.status = status;
  return err;
}

describe("passwordChange validation helpers", () => {
  it("counts Unicode code points and UTF-8 bytes accurately", () => {
    expect(passwordCharCount("abcdefgh")).toBe(8);
    expect(passwordUtf8ByteLength("abcdefgh")).toBe(8);

    // 4 astral emoji = 4 chars (not 8 UTF-16 code units), 16 UTF-8 bytes
    expect(passwordCharCount("😀😀😀😀")).toBe(4);
    expect(passwordUtf8ByteLength("😀😀😀😀")).toBe(16);

    // 24 CJK chars = 24 chars, 72 UTF-8 bytes (exact limit)
    const cjk72 = "密".repeat(24);
    expect(passwordCharCount(cjk72)).toBe(24);
    expect(passwordUtf8ByteLength(cjk72)).toBe(72);

    // 25 CJK chars = 75 UTF-8 bytes (over 72-byte limit)
    const cjk75 = "密".repeat(25);
    expect(passwordUtf8ByteLength(cjk75)).toBe(75);
  });

  it("rejects forbidden placeholder passwords and CHANGE_ME substrings", () => {
    expect(isForbiddenPlaceholderPassword("password")).toBe(true);
    expect(isForbiddenPlaceholderPassword("PASSWORD")).toBe(true);
    expect(isForbiddenPlaceholderPassword("admin")).toBe(true);
    expect(isForbiddenPlaceholderPassword("Admin123")).toBe(true);
    expect(isForbiddenPlaceholderPassword("12345678")).toBe(true);
    expect(isForbiddenPlaceholderPassword("CHANGE_ME")).toBe(true);
    expect(isForbiddenPlaceholderPassword("prefix_CHANGE_ME_2026")).toBe(true);

    expect(isForbiddenPlaceholderPassword("StrongPass!2026")).toBe(false);
    expect(isForbiddenPlaceholderPassword("my-admin-archive-2026")).toBe(false);
  });

  it("validates required fields, length/UTF-8 bounds, placeholders, reuse, and confirmation", () => {
    const empty = validatePasswordChangeInput({
      currentPassword: "",
      newPassword: "",
      confirmPassword: "",
    });
    expect(empty.valid).toBe(false);
    expect(empty.firstInvalidField).toBe("currentPassword");
    expect(empty.errors).toEqual({
      currentPassword: "请输入当前密码",
      newPassword: "请输入新密码",
      confirmPassword: "请再次输入新密码以确认",
    });

    const tooShort = validatePasswordChangeInput({
      currentPassword: "OldPassword!1",
      newPassword: "😀😀😀😀",
      confirmPassword: "😀😀😀😀",
    });
    expect(tooShort.valid).toBe(false);
    expect(tooShort.firstInvalidField).toBe("newPassword");
    expect(tooShort.errors.newPassword).toContain("8");

    const tooManyBytes = validatePasswordChangeInput({
      currentPassword: "OldPassword!1",
      newPassword: "密".repeat(25),
      confirmPassword: "密".repeat(25),
    });
    expect(tooManyBytes.valid).toBe(false);
    expect(tooManyBytes.firstInvalidField).toBe("newPassword");
    expect(tooManyBytes.errors.newPassword).toContain("72");
    expect(tooManyBytes.errors.newPassword).toContain("75");

    const exact72Bytes = validatePasswordChangeInput({
      currentPassword: "OldPassword!1",
      newPassword: "密".repeat(24),
      confirmPassword: "密".repeat(24),
    });
    expect(exact72Bytes.valid).toBe(true);
    expect(exact72Bytes.errors).toEqual({});

    const placeholder = validatePasswordChangeInput({
      currentPassword: "OldPassword!1",
      newPassword: "Admin123",
      confirmPassword: "Admin123",
    });
    expect(placeholder.valid).toBe(false);
    expect(placeholder.firstInvalidField).toBe("newPassword");
    expect(placeholder.errors.newPassword).toContain("强密码");

    const sameAsCurrent = validatePasswordChangeInput({
      currentPassword: "ValidPassword!1",
      newPassword: "ValidPassword!1",
      confirmPassword: "ValidPassword!1",
    });
    expect(sameAsCurrent.valid).toBe(false);
    expect(sameAsCurrent.firstInvalidField).toBe("newPassword");
    expect(sameAsCurrent.errors.newPassword).toBe("新密码必须与当前密码不同");

    const mismatch = validatePasswordChangeInput({
      currentPassword: "OldPassword!1",
      newPassword: "NewPassword!2",
      confirmPassword: "NewPassword!3",
    });
    expect(mismatch.valid).toBe(false);
    expect(mismatch.firstInvalidField).toBe("confirmPassword");
    expect(mismatch.errors.confirmPassword).toBe("两次输入的新密码不一致");

    // Passphrases with spaces are preserved verbatim (not trimmed)
    const withSpaces = validatePasswordChangeInput({
      currentPassword: " old passphrase ",
      newPassword: " new passphrase ",
      confirmPassword: " new passphrase ",
    });
    expect(withSpaces.valid).toBe(true);
  });
});

describe("classifyPasswordChangeError", () => {
  it("preserves backend 400 Chinese details and maps focus field", () => {
    expect(classifyPasswordChangeError(makeApiError("当前密码不正确", 400))).toEqual({
      message: "当前密码不正确",
      status: 400,
      unauthorized: false,
      focusField: "currentPassword",
    });

    expect(classifyPasswordChangeError(makeApiError("新密码必须与当前密码不同", 400))).toEqual({
      message: "新密码必须与当前密码不同",
      status: 400,
      unauthorized: false,
      focusField: "newPassword",
    });
  });

  it("maps 401, 403 CSRF, and 422 errors into clear Chinese messages", () => {
    expect(classifyPasswordChangeError(makeApiError("UNAUTHORIZED", 401))).toEqual({
      message: "登录状态已失效，请重新登录后再修改密码",
      status: 401,
      unauthorized: true,
      focusField: null,
    });

    const csrfErr = classifyPasswordChangeError(makeApiError("csrf validation failed", 403));
    expect(csrfErr.unauthorized).toBe(false);
    expect(csrfErr.status).toBe(403);
    expect(csrfErr.message).toContain("CSRF");

    const custom403 = classifyPasswordChangeError(makeApiError("来源校验失败", 403));
    expect(custom403.message).toBe("来源校验失败");

    const validation422 = classifyPasswordChangeError(
      makeApiError("new_password: Field required", 422),
    );
    expect(validation422.status).toBe(422);
    expect(validation422.message).toBe("请求字段格式不正确，请检查输入后重试");
  });
});

describe("usePasswordChange controller lifecycle & security hygiene", () => {
  afterEach(() => {
    vi.restoreAllMocks();
    vi.unstubAllGlobals();
  });

  it("submits valid passwords, prevents double submit, clears sensitive values, and triggers redirect cleanup", async () => {
    const req = deferred<{ ok: boolean }>();
    const submitPasswordChange = vi.fn(() => req.promise);
    const onAfterPasswordChanged = vi.fn(async () => {});
    const consoleSpy = vi.spyOn(console, "log").mockImplementation(() => {});
    const consoleErrSpy = vi.spyOn(console, "error").mockImplementation(() => {});
    const storageSetItem = vi.fn();
    vi.stubGlobal("localStorage", { setItem: storageSetItem, getItem: vi.fn(), removeItem: vi.fn() });
    vi.stubGlobal("sessionStorage", { setItem: storageSetItem, getItem: vi.fn(), removeItem: vi.fn() });

    const ctrl = usePasswordChange({ submitPasswordChange, onAfterPasswordChanged });
    ctrl.state.currentPassword = "OldSecret!2026";
    ctrl.state.newPassword = "NewSecret!2026";
    ctrl.state.confirmPassword = "NewSecret!2026";
    ctrl.state.showCurrentPassword = true;
    ctrl.state.showNewPassword = true;
    ctrl.state.showConfirmPassword = true;

    const first = ctrl.submit();
    expect(ctrl.state.submitting).toBe(true);

    // Concurrent submission while busy is blocked
    const second = await ctrl.submit();
    expect(second).toEqual({ ok: false, reason: "busy", focusField: null });
    expect(submitPasswordChange).toHaveBeenCalledTimes(1);
    expect(submitPasswordChange).toHaveBeenCalledWith("OldSecret!2026", "NewSecret!2026");

    req.resolve({ ok: true });
    const result = await first;
    expect(result).toEqual({ ok: true, reason: "success", focusField: null });
    expect(ctrl.state.submitting).toBe(false);
    expect(onAfterPasswordChanged).toHaveBeenCalledTimes(1);

    // Sensitive values and visibility toggles are wiped immediately
    expect(ctrl.state.currentPassword).toBe("");
    expect(ctrl.state.newPassword).toBe("");
    expect(ctrl.state.confirmPassword).toBe("");
    expect(ctrl.state.showCurrentPassword).toBe(false);
    expect(ctrl.state.showNewPassword).toBe(false);
    expect(ctrl.state.showConfirmPassword).toBe(false);

    // No password logging or browser storage persistence
    expect(consoleSpy).not.toHaveBeenCalled();
    expect(consoleErrSpy).not.toHaveBeenCalled();
    expect(storageSetItem).not.toHaveBeenCalled();
  });

  it("keeps inputs and surfaces retryable error on 400/403/422, then succeeds on retry", async () => {
    const submitPasswordChange = vi
      .fn()
      .mockRejectedValueOnce(makeApiError("当前密码不正确", 400))
      .mockResolvedValueOnce({ ok: true });
    const onAfterPasswordChanged = vi.fn(async () => {});

    const ctrl = usePasswordChange({ submitPasswordChange, onAfterPasswordChanged });
    ctrl.state.currentPassword = "WrongOld!123";
    ctrl.state.newPassword = "FreshStrong!2026";
    ctrl.state.confirmPassword = "FreshStrong!2026";

    const failed = await ctrl.submit();
    expect(failed).toEqual({
      ok: false,
      reason: "error",
      error: "当前密码不正确",
      status: 400,
      focusField: "currentPassword",
    });
    expect(ctrl.state.submitting).toBe(false);
    expect(ctrl.state.serverError).toBe("当前密码不正确");
    expect(ctrl.state.serverErrorField).toBe("currentPassword");
    expect(onAfterPasswordChanged).not.toHaveBeenCalled();

    // User fixes current password and retries cleanly
    ctrl.state.currentPassword = "CorrectOld!123";
    ctrl.clearFieldError("currentPassword");
    expect(ctrl.state.serverError).toBe("");
    expect(ctrl.state.serverErrorField).toBeNull();

    const retried = await ctrl.submit();
    expect(retried).toEqual({ ok: true, reason: "success", focusField: null });
    expect(onAfterPasswordChanged).toHaveBeenCalledTimes(1);
    expect(ctrl.state.currentPassword).toBe("");
    expect(ctrl.state.newPassword).toBe("");
    expect(ctrl.state.confirmPassword).toBe("");
  });

  it("clears sensitive fields and notifies on 401 unauthorized", async () => {
    const submitPasswordChange = vi.fn().mockRejectedValueOnce(makeApiError("UNAUTHORIZED", 401));
    const onAfterPasswordChanged = vi.fn();
    const onUnauthorized = vi.fn();

    const ctrl = usePasswordChange({
      submitPasswordChange,
      onAfterPasswordChanged,
      onUnauthorized,
    });
    ctrl.state.currentPassword = "OldSecret!2026";
    ctrl.state.newPassword = "NewSecret!2026";
    ctrl.state.confirmPassword = "NewSecret!2026";

    const result = await ctrl.submit();
    expect(result.ok).toBe(false);
    expect(result.reason).toBe("unauthorized");
    expect(result.status).toBe(401);
    expect(onAfterPasswordChanged).not.toHaveBeenCalled();
    expect(onUnauthorized).toHaveBeenCalledWith("登录状态已失效，请重新登录后再修改密码");
    expect(ctrl.state.currentPassword).toBe("");
    expect(ctrl.state.newPassword).toBe("");
    expect(ctrl.state.confirmPassword).toBe("");
  });

  it("runs post-password-change cleanup in deterministic order without calling logout", async () => {
    const events: string[] = [];
    await completePasswordChangeRedirect({
      clearAuthSession: () => events.push("clearAuth"),
      resetWorkspace: () => events.push("resetWorkspace"),
      closeCommand: () => events.push("closeCommand"),
      cancelConfirm: () => events.push("cancelConfirm"),
      notifySuccess: (title, detail) => events.push(`toast:${title}|${detail}`),
      navigateToLogin: async () => {
        events.push("navigate:/login");
      },
    });

    expect(events).toEqual([
      "clearAuth",
      "resetWorkspace",
      "closeCommand",
      "cancelConfirm",
      `toast:${PASSWORD_CHANGED_TOAST_TITLE}|${PASSWORD_CHANGED_TOAST_DETAIL}`,
      "navigate:/login",
    ]);
  });
});

describe("LoginView and AccountSecurityCard markup regressions", () => {
  it("does not display the legacy .env credential prompt on LoginView", () => {
    const source = readFileSync(new URL("./views/LoginView.vue", import.meta.url), "utf-8");
    expect(source).not.toContain(".env");
    expect(source).not.toContain("管理员凭据");
    expect(source).toContain("管理员登录");
  });

  it("wires AccountSecurityCard with password manager autocomplete and zero secret logging/persistence", () => {
    const card = readFileSync(
      new URL("./components/AccountSecurityCard.vue", import.meta.url),
      "utf-8",
    );
    const settings = readFileSync(new URL("./views/SettingsView.vue", import.meta.url), "utf-8");

    expect(card).toContain('autocomplete="username"');
    expect(card).toContain('autocomplete="current-password"');
    expect(card.match(/autocomplete="new-password"/g)).toHaveLength(2);
    expect(card).toContain("当前密码");
    expect(card).toContain("新密码");
    expect(card).toContain("确认新密码");
    expect(card).toContain("修改后需重新登录");
    expect(card).not.toContain(".env");
    expect(card).not.toMatch(/console\./);
    expect(card).not.toMatch(/localStorage|sessionStorage/);

    expect(settings).toContain("AccountSecurityCard");
    expect(settings).toContain("账号安全");
  });
});
