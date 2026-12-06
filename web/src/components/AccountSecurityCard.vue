<script setup lang="ts">
import { computed, nextTick, onUnmounted, ref } from "vue";
import { useRouter } from "vue-router";
import { AlertCircle, Eye, EyeOff, Lock, ShieldCheck } from "lucide-vue-next";
import {
  PASSWORD_MAX_UTF8_BYTES,
  PASSWORD_MIN_CHARS,
  completePasswordChangeRedirect,
  passwordCharCount,
  passwordUtf8ByteLength,
  usePasswordChange,
  type PasswordChangeField,
} from "../passwordChange";
import { useAuth } from "../stores/auth";
import { useUi } from "../stores/ui";
import { useWorkspace } from "../stores/workspace";
import StatusPill from "./ui/StatusPill.vue";

const auth = useAuth();
const ui = useUi();
const workspace = useWorkspace();
const router = useRouter();

const currentInputRef = ref<HTMLInputElement | null>(null);
const newInputRef = ref<HTMLInputElement | null>(null);
const confirmInputRef = ref<HTMLInputElement | null>(null);

const { state, reset, clearFieldError, submit } = usePasswordChange({
  submitPasswordChange: (currentPassword, newPassword) =>
    auth.changePassword(currentPassword, newPassword),
  onAfterPasswordChanged: async () => {
    await completePasswordChangeRedirect({
      clearAuthSession: () => auth.clearSession(),
      resetWorkspace: () => workspace.reset(),
      closeCommand: () => ui.closeCommand(),
      cancelConfirm: () => ui.resolveConfirm(false),
      notifySuccess: (title, detail) => ui.success(title, detail),
      navigateToLogin: () => router.replace("/login"),
    });
  },
  onUnauthorized: () => {
    ui.error("登录状态已失效", "请重新登录后再修改密码");
  },
});

const newPasswordCharCount = computed(() => passwordCharCount(state.newPassword));
const newPasswordByteLength = computed(() => passwordUtf8ByteLength(state.newPassword));

const hasAnyInput = computed(
  () =>
    state.currentPassword.length > 0 ||
    state.newPassword.length > 0 ||
    state.confirmPassword.length > 0,
);

const newPasswordDescribedBy = computed(() =>
  state.fieldErrors.newPassword
    ? "security-new-password-error security-new-password-hint"
    : "security-new-password-hint",
);

function focusField(field: PasswordChangeField) {
  const target =
    field === "currentPassword"
      ? currentInputRef.value
      : field === "newPassword"
        ? newInputRef.value
        : confirmInputRef.value;
  target?.focus();
}

async function handleSubmit() {
  const result = await submit();
  if (!result.ok && result.focusField) {
    await nextTick();
    focusField(result.focusField);
  }
}

onUnmounted(() => {
  reset();
});
</script>

<template>
  <section class="md-card p-5 sm:p-6" aria-labelledby="account-security-heading">
    <div class="flex flex-wrap items-center justify-between gap-3 border-b border-outline-variant/50 pb-5">
      <div>
        <div class="flex flex-wrap items-center gap-2.5">
          <h2 id="account-security-heading" class="md-title-lg text-on-surface">账号安全</h2>
          <StatusPill
            v-if="auth.user?.username"
            tone="neutral"
            :label="`管理员：${auth.user.username}`"
            size="xs"
          />
        </div>
        <p class="md-body-sm mt-1 text-on-surface-variant">
          修改管理员登录密码，修改后需重新登录。
        </p>
      </div>
    </div>

    <form class="mt-5 max-w-xl space-y-4" novalidate @submit.prevent="handleSubmit">
      <!-- Non-interactive username field for browser password managers -->
      <input
        type="text"
        name="username"
        autocomplete="username"
        :value="auth.user?.username || ''"
        readonly
        tabindex="-1"
        aria-hidden="true"
        class="sr-only"
      />

      <!-- Current Password -->
      <div class="space-y-1.5">
        <label for="security-current-password" class="md-label-md block text-on-surface-variant">
          当前密码
        </label>
        <div class="relative">
          <input
            id="security-current-password"
            ref="currentInputRef"
            v-model="state.currentPassword"
            name="current-password"
            :type="state.showCurrentPassword ? 'text' : 'password'"
            autocomplete="current-password"
            enterkeyhint="next"
            autocapitalize="off"
            autocorrect="off"
            spellcheck="false"
            placeholder="输入当前管理员密码"
            :disabled="state.submitting"
            :aria-invalid="
              Boolean(
                state.fieldErrors.currentPassword || state.serverErrorField === 'currentPassword',
              )
            "
            :aria-describedby="
              state.fieldErrors.currentPassword ? 'security-current-password-error' : undefined
            "
            class="md-input pr-11"
            :class="
              state.fieldErrors.currentPassword || state.serverErrorField === 'currentPassword'
                ? 'border-error focus:border-error focus:ring-error/20'
                : ''
            "
            @input="clearFieldError('currentPassword')"
          />
          <button
            type="button"
            class="absolute right-1.5 top-1/2 flex h-9 w-9 -translate-y-1/2 items-center justify-center rounded-full text-on-surface-variant transition-colors hover:bg-on-surface/[0.08] hover:text-on-surface focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-primary disabled:pointer-events-none disabled:opacity-45"
            :disabled="state.submitting"
            :aria-label="state.showCurrentPassword ? '隐藏当前密码' : '显示当前密码'"
            :aria-pressed="state.showCurrentPassword"
            @click="state.showCurrentPassword = !state.showCurrentPassword"
          >
            <EyeOff v-if="state.showCurrentPassword" class="h-4 w-4" />
            <Eye v-else class="h-4 w-4" />
          </button>
        </div>
        <p
          v-if="state.fieldErrors.currentPassword"
          id="security-current-password-error"
          class="text-[12px] font-medium text-error"
        >
          {{ state.fieldErrors.currentPassword }}
        </p>
      </div>

      <!-- New Password -->
      <div class="space-y-1.5">
        <div class="flex flex-wrap items-baseline justify-between gap-2">
          <label for="security-new-password" class="md-label-md text-on-surface-variant">
            新密码
          </label>
          <span
            v-if="state.newPassword.length > 0"
            class="tabular font-mono text-[11px]"
            :class="
              newPasswordByteLength > PASSWORD_MAX_UTF8_BYTES
                ? 'font-semibold text-error'
                : newPasswordCharCount >= PASSWORD_MIN_CHARS
                  ? 'text-success'
                  : 'text-on-surface-variant'
            "
          >
            {{ newPasswordCharCount }} 字符 · {{ newPasswordByteLength }}/{{ PASSWORD_MAX_UTF8_BYTES }} 字节
          </span>
        </div>
        <div class="relative">
          <input
            id="security-new-password"
            ref="newInputRef"
            v-model="state.newPassword"
            name="new-password"
            :type="state.showNewPassword ? 'text' : 'password'"
            autocomplete="new-password"
            enterkeyhint="next"
            autocapitalize="off"
            autocorrect="off"
            spellcheck="false"
            placeholder="输入新的管理员密码"
            :disabled="state.submitting"
            :aria-invalid="
              Boolean(state.fieldErrors.newPassword || state.serverErrorField === 'newPassword')
            "
            :aria-describedby="newPasswordDescribedBy"
            class="md-input pr-11"
            :class="
              state.fieldErrors.newPassword || state.serverErrorField === 'newPassword'
                ? 'border-error focus:border-error focus:ring-error/20'
                : ''
            "
            @input="clearFieldError('newPassword')"
          />
          <button
            type="button"
            class="absolute right-1.5 top-1/2 flex h-9 w-9 -translate-y-1/2 items-center justify-center rounded-full text-on-surface-variant transition-colors hover:bg-on-surface/[0.08] hover:text-on-surface focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-primary disabled:pointer-events-none disabled:opacity-45"
            :disabled="state.submitting"
            :aria-label="state.showNewPassword ? '隐藏新密码' : '显示新密码'"
            :aria-pressed="state.showNewPassword"
            @click="state.showNewPassword = !state.showNewPassword"
          >
            <EyeOff v-if="state.showNewPassword" class="h-4 w-4" />
            <Eye v-else class="h-4 w-4" />
          </button>
        </div>
        <p
          v-if="state.fieldErrors.newPassword"
          id="security-new-password-error"
          class="text-[12px] font-medium text-error"
        >
          {{ state.fieldErrors.newPassword }}
        </p>
        <p id="security-new-password-hint" class="text-[11.5px] leading-relaxed text-on-surface-variant">
          至少 {{ PASSWORD_MIN_CHARS }} 个字符，UTF-8 编码不超过 {{ PASSWORD_MAX_UTF8_BYTES }} 字节，不可使用默认占位符口令，且需与当前密码不同。
        </p>
      </div>

      <!-- Confirm New Password -->
      <div class="space-y-1.5">
        <label for="security-confirm-password" class="md-label-md block text-on-surface-variant">
          确认新密码
        </label>
        <div class="relative">
          <input
            id="security-confirm-password"
            ref="confirmInputRef"
            v-model="state.confirmPassword"
            name="confirm-new-password"
            :type="state.showConfirmPassword ? 'text' : 'password'"
            autocomplete="new-password"
            enterkeyhint="done"
            autocapitalize="off"
            autocorrect="off"
            spellcheck="false"
            placeholder="再次输入新密码"
            :disabled="state.submitting"
            :aria-invalid="
              Boolean(
                state.fieldErrors.confirmPassword || state.serverErrorField === 'confirmPassword',
              )
            "
            :aria-describedby="
              state.fieldErrors.confirmPassword ? 'security-confirm-password-error' : undefined
            "
            class="md-input pr-11"
            :class="
              state.fieldErrors.confirmPassword || state.serverErrorField === 'confirmPassword'
                ? 'border-error focus:border-error focus:ring-error/20'
                : ''
            "
            @input="clearFieldError('confirmPassword')"
          />
          <button
            type="button"
            class="absolute right-1.5 top-1/2 flex h-9 w-9 -translate-y-1/2 items-center justify-center rounded-full text-on-surface-variant transition-colors hover:bg-on-surface/[0.08] hover:text-on-surface focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-primary disabled:pointer-events-none disabled:opacity-45"
            :disabled="state.submitting"
            :aria-label="state.showConfirmPassword ? '隐藏确认新密码' : '显示确认新密码'"
            :aria-pressed="state.showConfirmPassword"
            @click="state.showConfirmPassword = !state.showConfirmPassword"
          >
            <EyeOff v-if="state.showConfirmPassword" class="h-4 w-4" />
            <Eye v-else class="h-4 w-4" />
          </button>
        </div>
        <p
          v-if="state.fieldErrors.confirmPassword"
          id="security-confirm-password-error"
          class="text-[12px] font-medium text-error"
        >
          {{ state.fieldErrors.confirmPassword }}
        </p>
      </div>

      <!-- Server Error Alert -->
      <div
        v-if="state.serverError"
        role="alert"
        class="flex items-start gap-2.5 rounded-[16px] bg-error-container px-4 py-3 text-[12.5px] font-medium text-on-error-container"
      >
        <AlertCircle class="mt-0.5 h-4 w-4 shrink-0" />
        <span class="min-w-0 break-words">{{ state.serverError }}</span>
      </div>

      <!-- Concise Re-login Notice -->
      <div
        class="flex items-start gap-2.5 rounded-[16px] bg-surface-low px-4 py-3 text-[12px] leading-relaxed text-on-surface-variant"
      >
        <ShieldCheck class="mt-0.5 h-4 w-4 shrink-0 text-primary" />
        <span>修改后需重新登录，所有旧会话将在密码更新成功后立即失效。</span>
      </div>

      <!-- Actions -->
      <div class="flex flex-col-reverse gap-2.5 pt-1 sm:flex-row sm:items-center sm:justify-end">
        <button
          v-if="hasAnyInput"
          type="button"
          class="md-btn-subtle w-full sm:w-auto"
          :disabled="state.submitting"
          @click="reset"
        >
          清空输入
        </button>
        <button
          type="submit"
          class="md-btn-filled w-full sm:w-auto"
          :disabled="state.submitting"
          :aria-busy="state.submitting"
        >
          <Lock v-if="!state.submitting" class="h-4 w-4" />
          <span
            v-else
            class="h-4 w-4 animate-spin rounded-full border-2 border-on-primary/30 border-t-on-primary"
            aria-hidden="true"
          />
          <span>{{ state.submitting ? "正在修改密码..." : "修改密码" }}</span>
        </button>
      </div>
    </form>
  </section>
</template>
