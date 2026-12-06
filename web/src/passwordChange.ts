import { reactive } from "vue";
import type { ApiError } from "./api";

export const PASSWORD_MIN_CHARS = 8;
export const PASSWORD_MAX_UTF8_BYTES = 72;

export const FORBIDDEN_PLACEHOLDER_PASSWORDS = [
  "password",
  "admin",
  "admin123",
  "12345678",
] as const;

export const FORBIDDEN_PLACEHOLDER_SUBSTRING = "CHANGE_ME";

export const PASSWORD_CHANGED_TOAST_TITLE = "管理员密码已修改";
export const PASSWORD_CHANGED_TOAST_DETAIL = "请使用新密码重新登录";

const FORBIDDEN_PLACEHOLDER_SET = new Set<string>(FORBIDDEN_PLACEHOLDER_PASSWORDS);
const utf8Encoder = typeof TextEncoder !== "undefined" ? new TextEncoder() : null;
const CJK_RE = /[\u3400-\u9fff]/;

export type PasswordChangeField = "currentPassword" | "newPassword" | "confirmPassword";

export type PasswordChangeFieldErrors = Partial<Record<PasswordChangeField, string>>;

export interface PasswordChangeInput {
  currentPassword: string;
  newPassword: string;
  confirmPassword: string;
}

export interface PasswordChangeValidationResult {
  valid: boolean;
  errors: PasswordChangeFieldErrors;
  firstInvalidField: PasswordChangeField | null;
}

export interface PasswordChangeErrorInfo {
  message: string;
  status?: number;
  unauthorized: boolean;
  focusField: PasswordChangeField | null;
}

export interface PasswordChangeState {
  currentPassword: string;
  newPassword: string;
  confirmPassword: string;
  showCurrentPassword: boolean;
  showNewPassword: boolean;
  showConfirmPassword: boolean;
  submitting: boolean;
  serverError: string;
  serverErrorField: PasswordChangeField | null;
  fieldErrors: PasswordChangeFieldErrors;
}

export interface PasswordChangeSubmitResult {
  ok: boolean;
  reason: "success" | "busy" | "validation" | "unauthorized" | "error";
  error?: string;
  status?: number;
  focusField: PasswordChangeField | null;
  fieldErrors?: PasswordChangeFieldErrors;
}

export interface PasswordChangeDeps {
  submitPasswordChange: (currentPassword: string, newPassword: string) => Promise<unknown>;
  onAfterPasswordChanged: () => void | Promise<void>;
  onUnauthorized?: (message: string) => void;
}

export interface PostPasswordChangeCleanupDeps {
  clearAuthSession: () => void;
  resetWorkspace: () => void;
  closeCommand?: () => void;
  cancelConfirm?: () => void;
  notifySuccess: (title: string, detail?: string) => void;
  navigateToLogin: () => unknown | Promise<unknown>;
}

export function passwordCharCount(value: string): number {
  return Array.from(value).length;
}

export function passwordUtf8ByteLength(value: string): number {
  if (utf8Encoder) {
    return utf8Encoder.encode(value).length;
  }
  let bytes = 0;
  for (const char of value) {
    const code = char.codePointAt(0) ?? 0;
    if (code <= 0x7f) bytes += 1;
    else if (code <= 0x7ff) bytes += 2;
    else if (code <= 0xffff) bytes += 3;
    else bytes += 4;
  }
  return bytes;
}

export function isForbiddenPlaceholderPassword(value: string): boolean {
  return (
    value.includes(FORBIDDEN_PLACEHOLDER_SUBSTRING) ||
    FORBIDDEN_PLACEHOLDER_SET.has(value.toLowerCase())
  );
}

export function validatePasswordChangeInput(
  input: PasswordChangeInput,
): PasswordChangeValidationResult {
  const errors: PasswordChangeFieldErrors = {};

  if (input.currentPassword.length === 0) {
    errors.currentPassword = "请输入当前密码";
  }

  if (input.newPassword.length === 0) {
    errors.newPassword = "请输入新密码";
  } else {
    const charCount = passwordCharCount(input.newPassword);
    const byteLength = passwordUtf8ByteLength(input.newPassword);
    if (charCount < PASSWORD_MIN_CHARS) {
      errors.newPassword = `新密码至少需要 ${PASSWORD_MIN_CHARS} 个字符`;
    } else if (byteLength > PASSWORD_MAX_UTF8_BYTES) {
      errors.newPassword = `新密码 UTF-8 编码不能超过 ${PASSWORD_MAX_UTF8_BYTES} 字节（当前 ${byteLength} 字节）`;
    } else if (isForbiddenPlaceholderPassword(input.newPassword)) {
      errors.newPassword = "请使用强密码，避免默认值和模板占位符";
    } else if (input.currentPassword.length > 0 && input.newPassword === input.currentPassword) {
      errors.newPassword = "新密码必须与当前密码不同";
    }
  }

  if (input.confirmPassword.length === 0) {
    errors.confirmPassword = "请再次输入新密码以确认";
  } else if (input.confirmPassword !== input.newPassword) {
    errors.confirmPassword = "两次输入的新密码不一致";
  }

  const fieldOrder: PasswordChangeField[] = [
    "currentPassword",
    "newPassword",
    "confirmPassword",
  ];
  const firstInvalidField = fieldOrder.find((field) => Boolean(errors[field])) ?? null;

  return {
    valid: firstInvalidField === null,
    errors,
    firstInvalidField,
  };
}

export function classifyPasswordChangeError(err: unknown): PasswordChangeErrorInfo {
  const apiErr = err as ApiError | undefined;
  const status = typeof apiErr?.status === "number" ? apiErr.status : undefined;
  const rawMessage =
    err instanceof Error ? err.message.trim() : typeof err === "string" ? err.trim() : "";

  if (status === 401 || rawMessage === "UNAUTHORIZED") {
    return {
      message: "登录状态已失效，请重新登录后再修改密码",
      status: 401,
      unauthorized: true,
      focusField: null,
    };
  }

  if (status === 403) {
    return {
      message: CJK_RE.test(rawMessage)
        ? rawMessage
        : "安全校验失败（CSRF 或同源验证未通过），请刷新页面后重试",
      status: 403,
      unauthorized: false,
      focusField: null,
    };
  }

  if (status === 422) {
    return {
      message: CJK_RE.test(rawMessage)
        ? rawMessage
        : "请求字段格式不正确，请检查输入后重试",
      status: 422,
      unauthorized: false,
      focusField: null,
    };
  }

  if (/failed to fetch|networkerror|load failed/i.test(rawMessage)) {
    return {
      message: "网络连接失败，请稍后重试",
      status,
      unauthorized: false,
      focusField: null,
    };
  }

  const message = rawMessage || "修改密码失败，请稍后重试";
  let focusField: PasswordChangeField | null = null;
  if (message.includes("当前密码") && !message.includes("新密码")) {
    focusField = "currentPassword";
  } else if (message.includes("新密码") || message.includes("密码")) {
    focusField = "newPassword";
  }

  return {
    message,
    status,
    unauthorized: false,
    focusField,
  };
}

export async function completePasswordChangeRedirect(
  deps: PostPasswordChangeCleanupDeps,
): Promise<void> {
  deps.clearAuthSession();
  deps.resetWorkspace();
  deps.closeCommand?.();
  deps.cancelConfirm?.();
  deps.notifySuccess(PASSWORD_CHANGED_TOAST_TITLE, PASSWORD_CHANGED_TOAST_DETAIL);
  await deps.navigateToLogin();
}

export function usePasswordChange(deps: PasswordChangeDeps) {
  const state = reactive<PasswordChangeState>({
    currentPassword: "",
    newPassword: "",
    confirmPassword: "",
    showCurrentPassword: false,
    showNewPassword: false,
    showConfirmPassword: false,
    submitting: false,
    serverError: "",
    serverErrorField: null,
    fieldErrors: {},
  });

  function clearSensitiveValues() {
    state.currentPassword = "";
    state.newPassword = "";
    state.confirmPassword = "";
    state.showCurrentPassword = false;
    state.showNewPassword = false;
    state.showConfirmPassword = false;
  }

  function reset() {
    clearSensitiveValues();
    state.serverError = "";
    state.serverErrorField = null;
    state.fieldErrors = {};
  }

  function clearFieldError(field: PasswordChangeField) {
    if (state.fieldErrors[field]) {
      const nextErrors = { ...state.fieldErrors };
      delete nextErrors[field];
      state.fieldErrors = nextErrors;
    }
    if (field === "newPassword" && state.fieldErrors.confirmPassword) {
      const nextErrors = { ...state.fieldErrors };
      delete nextErrors.confirmPassword;
      state.fieldErrors = nextErrors;
    }
    if (
      field === "currentPassword" &&
      state.fieldErrors.newPassword === "新密码必须与当前密码不同"
    ) {
      const nextErrors = { ...state.fieldErrors };
      delete nextErrors.newPassword;
      state.fieldErrors = nextErrors;
    }
    if (state.serverError) {
      state.serverError = "";
      state.serverErrorField = null;
    }
  }

  async function submit(): Promise<PasswordChangeSubmitResult> {
    if (state.submitting) {
      return { ok: false, reason: "busy", focusField: null };
    }

    const validation = validatePasswordChangeInput({
      currentPassword: state.currentPassword,
      newPassword: state.newPassword,
      confirmPassword: state.confirmPassword,
    });

    if (!validation.valid) {
      state.fieldErrors = validation.errors;
      state.serverError = "";
      state.serverErrorField = null;
      return {
        ok: false,
        reason: "validation",
        focusField: validation.firstInvalidField,
        fieldErrors: validation.errors,
      };
    }

    const currentPassword = state.currentPassword;
    const newPassword = state.newPassword;

    state.fieldErrors = {};
    state.serverError = "";
    state.serverErrorField = null;
    state.submitting = true;

    try {
      await deps.submitPasswordChange(currentPassword, newPassword);
      clearSensitiveValues();
      state.fieldErrors = {};
      state.serverError = "";
      state.serverErrorField = null;
      await deps.onAfterPasswordChanged();
      return { ok: true, reason: "success", focusField: null };
    } catch (err) {
      const info = classifyPasswordChangeError(err);
      if (info.unauthorized) {
        clearSensitiveValues();
        state.fieldErrors = {};
        state.serverError = info.message;
        state.serverErrorField = null;
        deps.onUnauthorized?.(info.message);
        return {
          ok: false,
          reason: "unauthorized",
          error: info.message,
          status: info.status,
          focusField: null,
        };
      }

      state.serverError = info.message;
      state.serverErrorField = info.focusField;
      return {
        ok: false,
        reason: "error",
        error: info.message,
        status: info.status,
        focusField: info.focusField,
      };
    } finally {
      state.submitting = false;
    }
  }

  return {
    state,
    clearSensitiveValues,
    reset,
    clearFieldError,
    submit,
  };
}
