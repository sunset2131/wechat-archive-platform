<script setup lang="ts">
import { computed, onMounted, onUnmounted, ref } from "vue";
import { RouterLink, RouterView, useRoute, useRouter } from "vue-router";
import {
  Activity,
  Archive,
  ChevronRight,
  Command,
  LayoutDashboard,
  LogOut,
  Menu,
  Monitor,
  Moon,
  Plus,
  Radio,
  Search,
  Settings,
  Sun,
  X,
} from "lucide-vue-next";
import { useAuth } from "../stores/auth";
import { useUi } from "../stores/ui";
import { useWorkspace } from "../stores/workspace";

const auth = useAuth();
const ui = useUi();
const workspace = useWorkspace();
const route = useRoute();
const router = useRouter();

const mobileMenuOpen = ref(false);
const userMenuOpen = ref(false);
const userMenuRef = ref<HTMLElement | null>(null);

const navItems = [
  { to: "/dashboard", label: "总览", icon: LayoutDashboard },
  { to: "/channels", label: "通道", icon: Radio },
  { to: "/runs", label: "运行", icon: Activity },
  { to: "/settings", label: "设置", icon: Settings },
];

const isFullHeight = computed(() => Boolean(route.meta.fullHeight));

const breadcrumbs = computed(() => {
  const path = route.path;
  if (path.startsWith("/channels/new")) {
    return [
      { label: "通道", to: "/channels" },
      { label: "新建通道", to: "" },
    ];
  }
  if (path.includes("/edit")) {
    const id = route.params.id;
    const ch = workspace.channels.find((item) => String(item.id) === String(id));
    return [
      { label: "通道", to: "/channels" },
      { label: ch?.name || `#${id}`, to: `/channels/${id}` },
      { label: "编辑配置", to: "" },
    ];
  }
  if (path.startsWith("/channels/")) {
    const id = route.params.id;
    const ch = workspace.channels.find((item) => String(item.id) === String(id));
    return [
      { label: "通道", to: "/channels" },
      { label: ch?.name || `通道 #${id}`, to: "" },
    ];
  }
  if (path.startsWith("/channels")) return [{ label: "通道目录", to: "" }];
  if (path.startsWith("/runs")) return [{ label: "运行监控", to: "" }];
  if (path.startsWith("/settings")) return [{ label: "系统设置", to: "" }];
  return [{ label: "总览", to: "" }];
});

const themeTitle = computed(() => {
  if (ui.themePreference === "light") return "浅色主题（点击切换深色）";
  if (ui.themePreference === "dark") return "深色主题（点击跟随系统）";
  return "跟随系统（点击切换浅色）";
});

function isActive(to: string) {
  return route.path === to || route.path.startsWith(`${to}/`);
}

function onDocumentClick(event: MouseEvent) {
  if (userMenuOpen.value && userMenuRef.value && !userMenuRef.value.contains(event.target as Node)) {
    userMenuOpen.value = false;
  }
}

async function logout() {
  userMenuOpen.value = false;
  try {
    await auth.logout();
    workspace.reset();
    await router.push("/login");
  } catch (e) {
    ui.error("退出登录失败", (e as Error).message);
  }
}

onMounted(() => {
  document.addEventListener("click", onDocumentClick);
  void workspace.ensureChannels();
});

onUnmounted(() => {
  document.removeEventListener("click", onDocumentClick);
});
</script>

<template>
  <div class="flex h-screen w-full overflow-hidden bg-canvas text-ink">
    <!-- Desktop Slim Navigation Rail -->
    <aside
      class="hidden w-[62px] shrink-0 flex-col items-center justify-between border-r border-line bg-surface py-3 lg:flex"
    >
      <div class="flex flex-col items-center gap-4">
        <RouterLink
          to="/dashboard"
          class="group flex h-9 w-9 items-center justify-center rounded-xl bg-accent text-accent-fg shadow-hairline transition-transform hover:scale-[1.03]"
          title="微信归档 · Archive Studio"
        >
          <Archive class="h-4 w-4" />
        </RouterLink>

        <nav class="flex flex-col items-center gap-1.5" aria-label="主导航">
          <RouterLink
            v-for="item in navItems"
            :key="item.to"
            :to="item.to"
            class="group relative flex h-10 w-10 flex-col items-center justify-center rounded-xl transition-colors"
            :class="
              isActive(item.to)
                ? 'bg-accent/10 text-accent'
                : 'text-ink-3 hover:bg-subtle hover:text-ink'
            "
            :title="item.label"
          >
            <span
              v-if="isActive(item.to)"
              class="absolute -left-[11px] h-5 w-[3px] rounded-r-full bg-accent"
            />
            <component :is="item.icon" class="h-[18px] w-[18px]" />
            <span
              v-if="item.to === '/runs' && workspace.runningRuns > 0"
              class="absolute right-1.5 top-1.5 flex h-2 w-2"
            >
              <span class="absolute inline-flex h-full w-full animate-ping rounded-full bg-info opacity-75" />
              <span class="relative inline-flex h-2 w-2 rounded-full bg-info" />
            </span>
          </RouterLink>
        </nav>
      </div>

      <div class="flex flex-col items-center gap-2">
        <RouterLink
          to="/channels/new"
          class="flex h-9 w-9 items-center justify-center rounded-xl border border-dashed border-line-strong text-ink-2 transition-colors hover:border-accent hover:bg-accent/10 hover:text-accent"
          title="新建通道"
        >
          <Plus class="h-4 w-4" />
        </RouterLink>

        <button
          type="button"
          class="flex h-9 w-9 items-center justify-center rounded-xl text-ink-3 transition-colors hover:bg-subtle hover:text-ink"
          :title="themeTitle"
          @click="ui.cycleTheme()"
        >
          <Sun v-if="ui.themePreference === 'light'" class="h-4 w-4" />
          <Moon v-else-if="ui.themePreference === 'dark'" class="h-4 w-4" />
          <Monitor v-else class="h-4 w-4" />
        </button>

        <div ref="userMenuRef" class="relative">
          <button
            type="button"
            class="flex h-8 w-8 items-center justify-center rounded-full border border-line bg-subtle text-xs font-semibold text-ink transition-colors hover:border-accent/50"
            :title="auth.user?.username || '管理员'"
            @click="userMenuOpen = !userMenuOpen"
          >
            {{ (auth.user?.username || "A").slice(0, 1).toUpperCase() }}
          </button>

          <Transition name="fade">
            <div
              v-if="userMenuOpen"
              class="absolute bottom-0 left-12 z-50 w-48 rounded-xl border border-line bg-elevated p-1.5 shadow-popover"
            >
              <div class="border-b border-line px-2.5 py-2">
                <div class="truncate text-xs font-semibold text-ink">{{ auth.user?.username }}</div>
                <div class="mt-0.5 text-[10px] text-ink-3">本机只读归档管理员</div>
              </div>
              <button
                type="button"
                class="mt-1 flex w-full items-center gap-2 rounded-lg px-2.5 py-1.5 text-xs text-danger transition-colors hover:bg-danger/10"
                @click="logout"
              >
                <LogOut class="h-3.5 w-3.5" />
                退出登录
              </button>
            </div>
          </Transition>
        </div>
      </div>
    </aside>

    <!-- Mobile Navigation Drawer -->
    <Transition name="fade">
      <div
        v-if="mobileMenuOpen"
        class="fixed inset-0 z-50 flex lg:hidden"
        @click.self="mobileMenuOpen = false"
      >
        <div class="fixed inset-0 bg-black/45 backdrop-blur-[1px]" @click="mobileMenuOpen = false" />
        <aside class="relative z-10 flex h-full w-64 flex-col border-r border-line bg-surface">
          <div class="flex h-14 items-center justify-between border-b border-line px-4">
            <div class="flex items-center gap-2.5">
              <div class="flex h-8 w-8 items-center justify-center rounded-lg bg-accent text-accent-fg">
                <Archive class="h-4 w-4" />
              </div>
              <div>
                <div class="text-sm font-semibold text-ink">微信归档</div>
                <div class="text-[10px] text-ink-3">Archive Studio</div>
              </div>
            </div>
            <button
              type="button"
              class="rounded-lg p-1.5 text-ink-3 hover:bg-subtle hover:text-ink"
              @click="mobileMenuOpen = false"
            >
              <X class="h-4 w-4" />
            </button>
          </div>
          <nav class="flex-1 space-y-1 p-3">
            <RouterLink
              v-for="item in navItems"
              :key="item.to"
              :to="item.to"
              class="flex items-center gap-3 rounded-xl px-3 py-2.5 text-sm transition-colors"
              :class="
                isActive(item.to)
                  ? 'bg-accent/10 font-medium text-accent'
                  : 'text-ink-2 hover:bg-subtle hover:text-ink'
              "
              @click="mobileMenuOpen = false"
            >
              <component :is="item.icon" class="h-4 w-4" />
              <span>{{ item.label }}</span>
            </RouterLink>
          </nav>
          <div class="border-t border-line p-3 space-y-2">
            <button
              type="button"
              class="wa-btn w-full justify-between"
              @click="ui.cycleTheme()"
            >
              <span>外观模式</span>
              <span class="text-ink-2">{{
                ui.themePreference === "light" ? "浅色" : ui.themePreference === "dark" ? "深色" : "系统"
              }}</span>
            </button>
            <button
              type="button"
              class="wa-btn-danger w-full"
              @click="logout"
            >
              <LogOut class="h-3.5 w-3.5" />
              退出登录（{{ auth.user?.username }}）
            </button>
          </div>
        </aside>
      </div>
    </Transition>

    <!-- Main Workspace Column -->
    <div class="flex min-w-0 flex-1 flex-col overflow-hidden">
      <header
        class="flex h-[52px] shrink-0 items-center justify-between gap-3 border-b border-line bg-surface/90 px-4 backdrop-blur lg:px-6"
      >
        <div class="flex min-w-0 items-center gap-2">
          <button
            type="button"
            class="flex h-8 w-8 items-center justify-center rounded-lg text-ink-2 hover:bg-subtle lg:hidden"
            aria-label="打开菜单"
            @click="mobileMenuOpen = true"
          >
            <Menu class="h-4 w-4" />
          </button>

          <nav class="flex min-w-0 items-center gap-1.5 text-xs" aria-label="路径">
            <template v-for="(crumb, index) in breadcrumbs" :key="`${crumb.label}-${index}`">
              <ChevronRight v-if="index > 0" class="h-3.5 w-3.5 shrink-0 text-ink-3" />
              <RouterLink
                v-if="crumb.to"
                :to="crumb.to"
                class="truncate text-ink-2 transition-colors hover:text-ink"
              >
                {{ crumb.label }}
              </RouterLink>
              <span v-else class="truncate font-semibold text-ink">{{ crumb.label }}</span>
            </template>
          </nav>
        </div>

        <div class="flex items-center gap-2">
          <button
            type="button"
            class="flex items-center gap-2 rounded-lg border border-line bg-canvas/80 px-2.5 py-1.5 text-xs text-ink-2 transition-colors hover:border-line-strong hover:text-ink"
            @click="ui.openCommand()"
          >
            <Search class="h-3.5 w-3.5 text-ink-3" />
            <span class="hidden sm:inline">快速跳转或执行命令...</span>
            <kbd class="wa-kbd hidden sm:inline-flex items-center gap-0.5">
              <Command class="h-2.5 w-2.5" />K
            </kbd>
          </button>
        </div>
      </header>

      <main
        class="min-h-0 flex-1"
        :class="isFullHeight ? 'overflow-hidden' : 'overflow-y-auto scroll-thin'"
      >
        <RouterView />
      </main>
    </div>
  </div>
</template>
