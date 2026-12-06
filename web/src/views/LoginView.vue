<script setup lang="ts">
import { ref } from "vue";
import { useRouter } from "vue-router";
import {
  AlertCircle,
  Archive,
  ArrowRight,
  Database,
  Eye,
  EyeOff,
  Globe2,
  Lock,
  ShieldCheck,
} from "lucide-vue-next";
import { useAuth } from "../stores/auth";
import ThemeMenuPopover from "../components/ui/ThemeMenuPopover.vue";

const auth = useAuth();
const router = useRouter();

const username = ref("admin");
const password = ref("");
const showPassword = ref(false);
const error = ref("");
const loading = ref(false);

async function submit() {
  if (!username.value.trim() || !password.value || loading.value) return;
  error.value = "";
  loading.value = true;
  try {
    await auth.login(username.value.trim(), password.value);
    await router.push("/dashboard");
  } catch (e) {
    error.value =
      (e as Error).message === "UNAUTHORIZED" ? "管理员账号或密码不正确" : (e as Error).message;
  } finally {
    loading.value = false;
  }
}
</script>

<template>
  <div class="relative flex min-h-screen bg-surface text-on-surface">
    <!-- Top Right Theme & Dynamic Seed Controls -->
    <div class="fixed right-5 top-5 z-20 rounded-full bg-surface-lowest/90 p-1 shadow-m3-1 backdrop-blur">
      <ThemeMenuPopover align="right" />
    </div>

    <!-- Left M3 Expressive Brand & Capability Panel (Desktop) -->
    <section
      class="relative hidden w-[48%] flex-col justify-between overflow-hidden bg-surface-low p-10 lg:flex xl:p-14"
    >
      <!-- Subtle Expressive M3 Geometric Motifs -->
      <svg
        class="pointer-events-none absolute -right-24 -top-24 h-[420px] w-[420px] text-primary-container/55"
        viewBox="0 0 200 200"
        fill="currentColor"
        aria-hidden="true"
      >
        <path
          d="M100 12C120 12 132 28 148 38C164 48 184 52 188 72C192 92 178 108 176 128C174 148 182 168 166 180C150 192 128 182 108 186C88 190 70 200 52 188C34 176 34 154 24 136C14 118 4 102 12 82C20 62 42 58 56 44C70 30 80 12 100 12Z"
        />
      </svg>
      <svg
        class="pointer-events-none absolute -bottom-24 -left-16 h-[320px] w-[320px] text-tertiary-container/45"
        viewBox="0 0 200 200"
        fill="currentColor"
        aria-hidden="true"
      >
        <rect x="24" y="24" width="152" height="152" rx="56" transform="rotate(14 100 100)" />
      </svg>

      <!-- Brand Mark -->
      <div class="relative z-10 flex items-center gap-3.5">
        <div
          class="flex h-12 w-12 items-center justify-center rounded-[18px] bg-primary text-on-primary shadow-m3-2"
        >
          <Archive class="h-6 w-6" />
        </div>
        <div>
          <div class="text-[16px] font-bold tracking-tight text-on-surface">微信归档</div>
          <div class="font-mono text-[11px] font-medium tracking-wide text-on-surface-variant">
            LOCAL-FIRST ARCHIVE WORKBENCH
          </div>
        </div>
      </div>

      <!-- Editorial Headline & Capabilities -->
      <div class="relative z-10 max-w-lg space-y-6">
        <div
          class="inline-flex items-center gap-2 rounded-full bg-primary-container px-3.5 py-1.5 text-[12px] font-semibold text-on-primary-container"
        >
          <ShieldCheck class="h-4 w-4" />
          全本地只读采集 · 零云端上传
        </div>

        <h1 class="md-display-sm text-on-surface">
          把重要对话沉淀为清晰、可检索的长期本地档案。
        </h1>

        <p class="md-body-lg text-on-surface-variant">
          以通道为单位隔离白名单会话与采集计划，增量归档至 PostgreSQL，并通过受控只读 API 与隔离视图安全衔接本地工作流。
        </p>

        <div class="grid grid-cols-3 gap-3 pt-2">
          <div class="rounded-[20px] bg-surface-lowest/90 p-4 shadow-m3-1">
            <div class="mb-2 flex h-9 w-9 items-center justify-center rounded-[12px] bg-primary-container text-on-primary-container">
              <ShieldCheck class="h-4 w-4" />
            </div>
            <div class="font-mono text-[12.5px] font-bold text-on-surface">SQLCipher</div>
            <div class="mt-0.5 text-[11.5px] text-on-surface-variant">快照校验与本地解码</div>
          </div>

          <div class="rounded-[20px] bg-surface-lowest/90 p-4 shadow-m3-1">
            <div class="mb-2 flex h-9 w-9 items-center justify-center rounded-[12px] bg-tertiary-container text-on-tertiary-container">
              <Database class="h-4 w-4" />
            </div>
            <div class="font-mono text-[12.5px] font-bold text-on-surface">PG 隔离视图</div>
            <div class="mt-0.5 text-[11.5px] text-on-surface-variant">按通道独立只读角色</div>
          </div>

          <div class="rounded-[20px] bg-surface-lowest/90 p-4 shadow-m3-1">
            <div class="mb-2 flex h-9 w-9 items-center justify-center rounded-[12px] bg-secondary-container text-on-secondary-container">
              <Globe2 class="h-4 w-4" />
            </div>
            <div class="font-mono text-[12.5px] font-bold text-on-surface">只读 API</div>
            <div class="mt-0.5 text-[11.5px] text-on-surface-variant">主端口共享 / 独立端口</div>
          </div>
        </div>
      </div>

      <div class="relative z-10 flex items-center gap-2 text-[12px] text-on-surface-variant">
        <span class="h-2 w-2 rounded-full bg-primary" />
        <span>系统默认不采集任何消息，仅在显式创建并启用通道白名单后开始运行。</span>
      </div>
    </section>

    <!-- Right Sign-In Column -->
    <section class="flex flex-1 flex-col items-center justify-center px-5 py-12">
      <div class="w-full max-w-[420px]">
        <!-- Mobile Brand Header -->
        <div class="mb-8 flex items-center gap-3 lg:hidden">
          <div class="flex h-11 w-11 items-center justify-center rounded-[16px] bg-primary text-on-primary shadow-m3-1">
            <Archive class="h-5 w-5" />
          </div>
          <div>
            <div class="text-[17px] font-bold text-on-surface">微信归档</div>
            <div class="text-[12px] text-on-surface-variant">本地聊天归档工作台</div>
          </div>
        </div>

        <div class="md-card rounded-[28px] p-7 shadow-m3-2 sm:p-8">
          <div class="mb-6">
            <h2 class="md-headline-md text-on-surface">管理员登录</h2>
            <p class="md-body-sm mt-1.5 text-on-surface-variant">
              请输入本机 <code class="rounded bg-surface-container px-1.5 py-0.5 font-mono text-[11.5px]">.env</code> 中配置的管理员凭据
            </p>
          </div>

          <form class="space-y-4" @submit.prevent="submit">
            <div class="space-y-1.5">
              <label for="login-username" class="md-label-md block text-on-surface-variant">
                管理员账号
              </label>
              <input
                id="login-username"
                v-model="username"
                class="md-input"
                autocomplete="username"
                placeholder="admin"
                required
              />
            </div>

            <div class="space-y-1.5">
              <label for="login-password" class="md-label-md block text-on-surface-variant">
                密码
              </label>
              <div class="relative">
                <input
                  id="login-password"
                  v-model="password"
                  :type="showPassword ? 'text' : 'password'"
                  class="md-input pr-11"
                  autocomplete="current-password"
                  placeholder="输入管理员密码"
                  required
                />
                <button
                  type="button"
                  class="absolute right-2 top-1/2 flex h-8 w-8 -translate-y-1/2 items-center justify-center rounded-full text-on-surface-variant transition-colors hover:bg-on-surface/[0.08] hover:text-on-surface focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-primary"
                  :aria-label="showPassword ? '隐藏密码' : '显示密码'"
                  @click="showPassword = !showPassword"
                >
                  <EyeOff v-if="showPassword" class="h-4 w-4" />
                  <Eye v-else class="h-4 w-4" />
                </button>
              </div>
            </div>

            <div
              v-if="error"
              role="alert"
              class="flex items-start gap-2.5 rounded-[16px] bg-error-container px-4 py-3 text-[12.5px] font-medium text-on-error-container"
            >
              <AlertCircle class="mt-0.5 h-4 w-4 shrink-0" />
              <span class="min-w-0 break-words">{{ error }}</span>
            </div>

            <button
              type="submit"
              class="md-btn-filled mt-2 w-full py-3 text-[14px]"
              :disabled="loading || !password || !username.trim()"
            >
              <Lock v-if="!loading" class="h-4 w-4" />
              <span
                v-else
                class="h-4 w-4 animate-spin rounded-full border-2 border-on-primary/30 border-t-on-primary"
              />
              <span>{{ loading ? "正在验证身份..." : "进入归档工作台" }}</span>
              <ArrowRight v-if="!loading" class="h-4 w-4" />
            </button>
          </form>
        </div>

        <p class="mt-5 text-center text-[12px] text-on-surface-variant">
          登录会话通过 HttpOnly Cookie 与 CSRF 令牌双重保护
        </p>
      </div>
    </section>
  </div>
</template>
