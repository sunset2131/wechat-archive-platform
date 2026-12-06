<script setup lang="ts">
import { ref } from "vue";
import { useRouter } from "vue-router";
import { Archive, ArrowRight, Eye, EyeOff, Lock, Monitor, Moon, ShieldCheck, Sun } from "lucide-vue-next";
import { useAuth } from "../stores/auth";
import { useUi } from "../stores/ui";

const auth = useAuth();
const ui = useUi();
const router = useRouter();

const username = ref("admin");
const password = ref("");
const showPassword = ref(false);
const error = ref("");
const loading = ref(false);

async function submit() {
  if (!username.value.trim() || !password.value) return;
  error.value = "";
  loading.value = true;
  try {
    await auth.login(username.value.trim(), password.value);
    await router.push("/dashboard");
  } catch (e) {
    error.value = (e as Error).message === "UNAUTHORIZED" ? "管理员账号或密码不正确" : (e as Error).message;
  } finally {
    loading.value = false;
  }
}
</script>

<template>
  <div class="relative flex min-h-screen bg-canvas text-ink">
    <button
      type="button"
      class="fixed right-4 top-4 z-20 flex h-9 w-9 items-center justify-center rounded-xl border border-line bg-surface text-ink-2 shadow-hairline transition-colors hover:border-line-strong hover:text-ink"
      title="切换外观主题"
      @click="ui.cycleTheme()"
    >
      <Sun v-if="ui.themePreference === 'light'" class="h-4 w-4" />
      <Moon v-else-if="ui.themePreference === 'dark'" class="h-4 w-4" />
      <Monitor v-else class="h-4 w-4" />
    </button>

    <!-- Left Editorial Brand Panel -->
    <section
      class="login-grid-bg relative hidden w-[46%] flex-col justify-between overflow-hidden border-r border-line bg-surface p-10 lg:flex xl:p-14"
    >
      <div class="flex items-center gap-3">
        <div class="flex h-10 w-10 items-center justify-center rounded-xl bg-accent text-accent-fg shadow-hairline">
          <Archive class="h-5 w-5" />
        </div>
        <div>
          <div class="text-sm font-semibold tracking-tight text-ink">微信归档</div>
          <div class="font-mono text-[11px] text-ink-3">LOCAL-FIRST ARCHIVE STUDIO</div>
        </div>
      </div>

      <div class="max-w-md space-y-6">
        <div class="inline-flex items-center gap-2 rounded-full border border-accent/25 bg-accent/10 px-3 py-1 text-[11px] font-medium text-accent">
          <ShieldCheck class="h-3.5 w-3.5" />
          全本地只读处理 · 零云端依赖
        </div>
        <h1 class="text-3xl font-semibold leading-tight tracking-tight text-ink">
          让每一段重要的对话，成为可检索、可沉淀的长期档案。
        </h1>
        <p class="text-sm leading-relaxed text-ink-2">
          按通道隔离白名单会话、定时增量归档至 PostgreSQL，并通过独立只读视图与受控 API 接入你的本地工具链。
        </p>

        <div class="grid grid-cols-3 gap-3 pt-2">
          <div class="rounded-xl border border-line bg-canvas/80 p-3">
            <div class="font-mono text-xs font-semibold text-ink">SQLCipher</div>
            <div class="mt-0.5 text-[11px] text-ink-3">快照校验解析</div>
          </div>
          <div class="rounded-xl border border-line bg-canvas/80 p-3">
            <div class="font-mono text-xs font-semibold text-ink">PG Views</div>
            <div class="mt-0.5 text-[11px] text-ink-3">按通道角色隔离</div>
          </div>
          <div class="rounded-xl border border-line bg-canvas/80 p-3">
            <div class="font-mono text-xs font-semibold text-ink">Read API</div>
            <div class="mt-0.5 text-[11px] text-ink-3">主端口 / 独立端口</div>
          </div>
        </div>
      </div>

      <div class="text-xs text-ink-3">
        数据默认不采集，需在面板内显式启用通道与白名单。
      </div>
    </section>

    <!-- Right Sign-In Column -->
    <section class="flex flex-1 flex-col items-center justify-center px-5 py-10">
      <div class="w-full max-w-[380px]">
        <div class="mb-8 flex items-center gap-3 lg:hidden">
          <div class="flex h-10 w-10 items-center justify-center rounded-xl bg-accent text-accent-fg">
            <Archive class="h-5 w-5" />
          </div>
          <div>
            <div class="text-base font-semibold text-ink">微信归档</div>
            <div class="text-xs text-ink-3">Local Archive Studio</div>
          </div>
        </div>

        <div class="mb-6">
          <h2 class="text-xl font-semibold tracking-tight text-ink">管理员登录</h2>
          <p class="mt-1.5 text-xs text-ink-2">使用本机 `.env` 中配置的管理员凭据进入工作台</p>
        </div>

        <form class="wa-panel space-y-4 p-6" @submit.prevent="submit">
          <div class="space-y-1.5">
            <label for="login-username" class="block text-xs font-medium text-ink-2">管理员账号</label>
            <input
              id="login-username"
              v-model="username"
              class="wa-input"
              autocomplete="username"
              placeholder="admin"
              required
            />
          </div>

          <div class="space-y-1.5">
            <label for="login-password" class="block text-xs font-medium text-ink-2">密码</label>
            <div class="relative">
              <input
                id="login-password"
                v-model="password"
                :type="showPassword ? 'text' : 'password'"
                class="wa-input pr-10"
                autocomplete="current-password"
                placeholder="输入管理员密码"
                required
              />
              <button
                type="button"
                class="absolute right-2.5 top-1/2 -translate-y-1/2 rounded-md p-1 text-ink-3 transition-colors hover:text-ink"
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
            class="rounded-lg border border-danger/25 bg-danger/10 px-3 py-2 text-xs text-danger"
          >
            {{ error }}
          </div>

          <button
            type="submit"
            class="wa-btn-primary w-full py-2.5 text-sm"
            :disabled="loading || !password || !username.trim()"
          >
            <Lock v-if="!loading" class="h-3.5 w-3.5" />
            <span v-else class="h-3.5 w-3.5 animate-spin rounded-full border-2 border-accent-fg/30 border-t-accent-fg" />
            <span>{{ loading ? "验证中..." : "进入工作台" }}</span>
            <ArrowRight v-if="!loading" class="h-3.5 w-3.5" />
          </button>
        </form>

        <p class="mt-5 text-center text-[11px] text-ink-3">
          会话采用 HttpOnly Cookie 与 CSRF 令牌双重校验
        </p>
      </div>
    </section>
  </div>
</template>
