<script setup lang="ts">
import { computed, onMounted, onUnmounted, ref, watch } from "vue";
import { RouterLink, RouterView, useRoute, useRouter, type RouteLocationNormalizedLoaded } from "vue-router";
import {
  Activity,
  Archive,
  ChevronRight,
  Command,
  LayoutDashboard,
  LogOut,
  PanelLeftClose,
  PanelLeftOpen,
  Plus,
  Radio,
  Search,
  Settings,
  Star,
} from "lucide-vue-next";
import { useAuth } from "../stores/auth";
import { useUi } from "../stores/ui";
import { useWorkspace } from "../stores/workspace";
import { closeAllTransientOverlays } from "../modal";
import { clearElementInert, markElementInert, resolveRouteViewKey } from "../motion";
import ThemeMenuPopover from "../components/ui/ThemeMenuPopover.vue";

const auth = useAuth();
const ui = useUi();
const workspace = useWorkspace();
const route = useRoute();
const router = useRouter();

const userMenuOpen = ref(false);
const userMenuRef = ref<HTMLElement | null>(null);
const mobileUserMenuOpen = ref(false);
const mobileUserMenuRef = ref<HTMLElement | null>(null);
const mainViewportRef = ref<HTMLElement | null>(null);

const navItems = [
  { to: "/dashboard", label: "总览", shortLabel: "总览", icon: LayoutDashboard },
  { to: "/channels", label: "通道目录", shortLabel: "通道", icon: Radio },
  { to: "/runs", label: "运行监控", shortLabel: "运行", icon: Activity },
  { to: "/settings", label: "系统设置", shortLabel: "设置", icon: Settings },
];

const isFullHeight = computed(() => Boolean(route.meta.fullHeight));

function viewKeyForRoute(targetRoute: RouteLocationNormalizedLoaded): string {
  return resolveRouteViewKey({
    path: targetRoute.path,
    matchedPath: targetRoute.matched[targetRoute.matched.length - 1]?.path,
    viewKey: targetRoute.meta.viewKey,
  });
}

const currentViewKey = computed(() => viewKeyForRoute(route));

watch(currentViewKey, () => {
  userMenuOpen.value = false;
  mobileUserMenuOpen.value = false;
  closeAllTransientOverlays({ restoreFocus: false });
  if (mainViewportRef.value) {
    mainViewportRef.value.scrollTop = 0;
  }
});

function onPageBeforeLeave(el: Element) {
  closeAllTransientOverlays({ restoreFocus: false });
  markElementInert(el);
}

function onPageEnter(el: Element) {
  clearElementInert(el);
}

const pinnedChannels = computed(() => workspace.favoriteChannels);

const breadcrumbs = computed(() => {
  const path = route.path;
  if (path.startsWith("/channels/new")) {
    return [
      { label: "通道目录", to: "/channels" },
      { label: "新建通道", to: "" },
    ];
  }
  if (path.includes("/edit")) {
    const id = route.params.id;
    const ch = workspace.channels.find((item) => String(item.id) === String(id));
    return [
      { label: "通道目录", to: "/channels" },
      { label: ch?.name || `通道 #${id}`, to: `/channels/${id}` },
      { label: "编辑配置", to: "" },
    ];
  }
  if (path.startsWith("/channels/")) {
    const id = route.params.id;
    const ch = workspace.channels.find((item) => String(item.id) === String(id));
    return [
      { label: "通道目录", to: "/channels" },
      { label: ch?.name || `通道 #${id}`, to: "" },
    ];
  }
  if (path.startsWith("/channels")) return [{ label: "通道目录", to: "" }];
  if (path.startsWith("/runs")) return [{ label: "运行监控", to: "" }];
  if (path.startsWith("/settings")) return [{ label: "系统设置", to: "" }];
  return [{ label: "归档总览", to: "" }];
});

function isActive(to: string) {
  return route.path === to || route.path.startsWith(`${to}/`);
}

function onDocumentClick(event: MouseEvent) {
  const target = event.target as Node;
  if (userMenuOpen.value && userMenuRef.value && !userMenuRef.value.contains(target)) {
    userMenuOpen.value = false;
  }
  if (
    mobileUserMenuOpen.value &&
    mobileUserMenuRef.value &&
    !mobileUserMenuRef.value.contains(target)
  ) {
    mobileUserMenuOpen.value = false;
  }
}

async function logout() {
  userMenuOpen.value = false;
  mobileUserMenuOpen.value = false;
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
  <div class="flex h-screen w-full overflow-hidden bg-surface text-on-surface">
    <!-- Desktop M3 Expressive Expandable Navigation Rail -->
    <aside
      class="hidden shrink-0 flex-col justify-between border-r border-outline-variant/50 bg-surface-low py-3.5 transition-[width] duration-200 lg:flex"
      :class="ui.railExpanded ? 'w-[240px] px-3' : 'w-[86px] items-center px-2'"
      :style="{ transitionTimingFunction: 'var(--md-motion-standard)' }"
      aria-label="桌面导航栏"
    >
      <div class="flex min-h-0 flex-1 flex-col" :class="ui.railExpanded ? 'w-full' : 'items-center'">
        <!-- Brand & Collapse Toggle -->
        <div
          class="flex items-center"
          :class="ui.railExpanded ? 'justify-between px-1.5' : 'flex-col gap-2'"
        >
          <RouterLink
            to="/dashboard"
            class="group flex items-center gap-2.5 rounded-full focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-primary"
            title="微信与中移办公归档 · 本地聊天归档工作台"
          >
            <div
              class="flex h-10 w-10 shrink-0 items-center justify-center rounded-[14px] bg-primary text-on-primary shadow-m3-1 transition-all duration-200 group-hover:rounded-[18px]"
              :style="{ transitionTimingFunction: 'var(--md-motion-spatial)' }"
            >
              <Archive class="h-5 w-5" />
            </div>
            <div v-if="ui.railExpanded" class="min-w-0">
              <div class="truncate text-[14px] font-bold tracking-tight text-on-surface">微信与中移办公归档</div>
              <div class="truncate font-mono text-[10px] font-medium text-on-surface-variant">
                LOCAL ARCHIVE
              </div>
            </div>
          </RouterLink>

          <button
            type="button"
            class="md-icon-btn h-8 w-8"
            :title="ui.railExpanded ? '收起导航栏' : '展开导航栏'"
            :aria-label="ui.railExpanded ? '收起导航栏' : '展开导航栏'"
            @click="ui.toggleRail()"
          >
            <PanelLeftClose v-if="ui.railExpanded" class="h-4 w-4" />
            <PanelLeftOpen v-else class="h-4 w-4" />
          </button>
        </div>

        <!-- M3 Expressive FAB / Extended FAB -->
        <div class="mt-4" :class="ui.railExpanded ? 'w-full px-0.5' : ''">
          <RouterLink
            to="/channels/new"
            class="group flex items-center justify-center gap-2 bg-primary-container font-semibold text-on-primary-container shadow-m3-1 transition-all duration-200 hover:shadow-m3-2 hover:brightness-[0.97] focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-primary focus-visible:ring-offset-2 focus-visible:ring-offset-surface-low active:scale-[0.97] dark:hover:brightness-[1.08]"
            :class="
              ui.railExpanded
                ? 'h-12 w-full rounded-[16px] px-4 text-[13.5px] hover:rounded-[20px]'
                : 'h-12 w-12 rounded-[16px] hover:rounded-[22px]'
            "
            :style="{ transitionTimingFunction: 'var(--md-motion-spatial)' }"
            title="新建归档通道"
          >
            <Plus class="h-5 w-5 shrink-0" />
            <span v-if="ui.railExpanded" class="truncate">新建通道</span>
          </RouterLink>
        </div>

        <!-- Primary Navigation Destinations -->
        <nav
          class="mt-5 flex flex-col gap-1.5"
          :class="ui.railExpanded ? 'w-full' : 'w-full items-center'"
          aria-label="主导航"
        >
          <RouterLink
            v-for="item in navItems"
            :key="item.to"
            :to="item.to"
            class="group relative flex items-center outline-none focus-visible:ring-2 focus-visible:ring-primary"
            :class="
              ui.railExpanded
                ? [
                    'h-11 w-full gap-3 rounded-full px-3.5 transition-all duration-200',
                    isActive(item.to)
                      ? 'bg-secondary-container font-semibold text-on-secondary-container'
                      : 'font-medium text-on-surface-variant hover:bg-on-surface/[0.06] hover:text-on-surface',
                  ]
                : 'w-full flex-col gap-1 rounded-[16px] py-1 text-center'
            "
            :aria-current="isActive(item.to) ? 'page' : undefined"
          >
            <!-- Collapsed Pill Indicator around Icon -->
            <template v-if="!ui.railExpanded">
              <span
                class="relative flex h-8 w-14 items-center justify-center rounded-full transition-all duration-200"
                :class="
                  isActive(item.to)
                    ? 'bg-secondary-container text-on-secondary-container'
                    : 'text-on-surface-variant group-hover:bg-on-surface/[0.08] group-hover:text-on-surface'
                "
                :style="{ transitionTimingFunction: 'var(--md-motion-spatial)' }"
              >
                <component :is="item.icon" class="h-[19px] w-[19px]" />
                <span
                  v-if="item.to === '/runs' && workspace.runningRuns > 0"
                  class="absolute right-2.5 top-1 flex h-2 w-2"
                >
                  <span class="absolute inline-flex h-full w-full animate-ping rounded-full bg-info opacity-80" />
                  <span class="relative inline-flex h-2 w-2 rounded-full bg-info" />
                </span>
              </span>
              <span
                class="text-[11px] leading-tight"
                :class="
                  isActive(item.to)
                    ? 'font-bold text-on-surface'
                    : 'font-medium text-on-surface-variant group-hover:text-on-surface'
                "
              >
                {{ item.shortLabel }}
              </span>
            </template>

            <!-- Expanded Drawer Row -->
            <template v-else>
              <component :is="item.icon" class="h-[18px] w-[18px] shrink-0" />
              <span class="min-w-0 flex-1 truncate text-[13.5px]">{{ item.label }}</span>
              <span
                v-if="item.to === '/channels' && workspace.channels.length > 0"
                class="tabular rounded-full px-2 py-0.5 font-mono text-[11px] font-semibold"
                :class="
                  isActive(item.to)
                    ? 'bg-on-secondary-container/10 text-on-secondary-container'
                    : 'bg-surface-high text-on-surface-variant'
                "
              >
                {{ workspace.channels.length }}
              </span>
              <span
                v-if="item.to === '/runs' && workspace.runningRuns > 0"
                class="tabular inline-flex items-center gap-1 rounded-full bg-info-container px-2 py-0.5 font-mono text-[10.5px] font-bold text-on-info-container"
              >
                <span class="h-1.5 w-1.5 animate-pulse rounded-full bg-info" />
                {{ workspace.runningRuns }}
              </span>
            </template>
          </RouterLink>
        </nav>

        <!-- Favorite Quick Channels Section when Expanded -->
        <div
          v-if="ui.railExpanded && (pinnedChannels.length > 0 || workspace.channels.length > 0)"
          class="mt-5 flex min-h-0 flex-1 flex-col overflow-hidden border-t border-outline-variant/50 pt-4"
        >
          <div class="mb-2 flex items-center justify-between px-3">
            <span class="md-label-sm inline-flex items-center gap-1.5 text-on-surface-variant">
              <Star class="h-3 w-3 text-warning" :class="pinnedChannels.length > 0 ? 'fill-current' : ''" />
              收藏通道
            </span>
            <RouterLink
              to="/channels"
              class="text-[11px] font-semibold text-primary hover:underline"
            >
              全部
            </RouterLink>
          </div>
          <div v-if="pinnedChannels.length > 0" class="flex-1 space-y-0.5 overflow-y-auto scroll-thin">
            <RouterLink
              v-for="ch in pinnedChannels"
              :key="ch.id"
              :to="`/channels/${ch.id}`"
              class="flex items-center gap-2.5 rounded-full px-3 py-1.5 text-[12.5px] transition-colors"
              :class="
                route.path === `/channels/${ch.id}`
                  ? 'bg-primary-container/75 font-semibold text-on-primary-container'
                  : 'text-on-surface-variant hover:bg-on-surface/[0.05] hover:text-on-surface'
              "
            >
              <span
                class="h-2 w-2 shrink-0 rounded-full"
                :class="ch.enabled ? 'bg-primary' : 'bg-outline-variant'"
              />
              <span class="min-w-0 flex-1 truncate">{{ ch.name }}</span>
              <span class="tabular shrink-0 font-mono text-[10.5px] opacity-70">
                {{ ch.source_count }}
              </span>
            </RouterLink>
          </div>
          <p
            v-else
            class="px-3 py-2 text-[11.5px] leading-relaxed text-on-surface-variant/80"
          >
            暂无收藏通道，可在总览或通道目录点亮星标置顶。
          </p>
        </div>
      </div>

      <!-- Bottom Rail Utilities -->
      <div
        class="mt-3 flex shrink-0 items-center border-t border-outline-variant/50 pt-3"
        :class="ui.railExpanded ? 'justify-between gap-2 px-1' : 'flex-col gap-2'"
      >
        <ThemeMenuPopover :align="ui.railExpanded ? 'top-left' : 'top-left'" />

        <div ref="userMenuRef" class="relative" :class="ui.railExpanded ? 'min-w-0 flex-1' : ''">
          <button
            type="button"
            class="flex items-center gap-2.5 rounded-full border border-outline-variant/60 bg-surface-lowest transition-all hover:border-primary/40 hover:bg-surface-high focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-primary"
            :class="ui.railExpanded ? 'w-full px-2 py-1.5' : 'h-9 w-9 justify-center'"
            :title="auth.user?.username || '管理员'"
            @click="userMenuOpen = !userMenuOpen"
          >
            <span
              class="flex h-7 w-7 shrink-0 items-center justify-center rounded-full bg-tertiary-container text-[12px] font-bold text-on-tertiary-container"
            >
              {{ (auth.user?.username || "A").slice(0, 1).toUpperCase() }}
            </span>
            <span v-if="ui.railExpanded" class="min-w-0 flex-1 truncate text-left text-[12.5px] font-semibold text-on-surface">
              {{ auth.user?.username || "管理员" }}
            </span>
          </button>

          <Transition name="m3-dialog">
            <div
              v-if="userMenuOpen"
              class="absolute bottom-0 left-12 z-50 w-52 rounded-[20px] border border-outline-variant/60 bg-surface-high p-2 shadow-m3-3"
              :class="ui.railExpanded ? 'bottom-12 left-0' : 'bottom-0 left-12'"
            >
              <div class="border-b border-outline-variant/50 px-3 py-2.5">
                <div class="truncate text-[13px] font-semibold text-on-surface">
                  {{ auth.user?.username }}
                </div>
                <div class="mt-0.5 text-[11px] text-on-surface-variant">本机归档系统管理员</div>
              </div>
              <button
                type="button"
                class="mt-1.5 flex w-full items-center gap-2.5 rounded-[12px] px-3 py-2 text-[12.5px] font-semibold text-error transition-colors hover:bg-error-container hover:text-on-error-container"
                @click="logout"
              >
                <LogOut class="h-4 w-4" />
                退出登录
              </button>
            </div>
          </Transition>
        </div>
      </div>
    </aside>

    <!-- Main Workspace Column -->
    <div class="flex min-w-0 flex-1 flex-col overflow-hidden">
      <!-- M3 Compact Top App Bar -->
      <header
        class="flex h-[60px] shrink-0 items-center justify-between gap-3 border-b border-outline-variant/50 bg-surface-low/85 px-4 backdrop-blur-md lg:px-6"
      >
        <!-- Left: Mobile Brand + Breadcrumbs -->
        <div class="flex min-w-0 items-center gap-2.5">
          <RouterLink
            to="/dashboard"
            class="flex h-9 w-9 shrink-0 items-center justify-center rounded-[12px] bg-primary text-on-primary shadow-m3-1 lg:hidden"
            aria-label="微信与中移办公归档首页"
          >
            <Archive class="h-4 w-4" />
          </RouterLink>

          <nav class="flex min-w-0 items-center gap-1.5 text-[13.5px]" aria-label="面包屑导航">
            <template v-for="(crumb, index) in breadcrumbs" :key="`${crumb.label}-${index}`">
              <ChevronRight
                v-if="index > 0"
                class="h-4 w-4 shrink-0 text-on-surface-variant/65"
              />
              <RouterLink
                v-if="crumb.to"
                :to="crumb.to"
                class="truncate font-medium text-on-surface-variant transition-colors hover:text-primary"
              >
                {{ crumb.label }}
              </RouterLink>
              <span v-else class="truncate font-bold text-on-surface">{{ crumb.label }}</span>
            </template>
          </nav>
        </div>

        <!-- Right: M3 Search Pill + Active Indicator + Mobile Utilities -->
        <div class="flex shrink-0 items-center gap-2">
          <RouterLink
            v-if="workspace.runningRuns > 0"
            to="/runs"
            class="hidden items-center gap-1.5 rounded-full bg-info-container px-3 py-1.5 text-[12px] font-semibold text-on-info-container transition-transform hover:scale-[1.02] sm:inline-flex"
          >
            <span class="relative flex h-2 w-2">
              <span class="absolute inline-flex h-full w-full animate-ping rounded-full bg-info opacity-75" />
              <span class="relative inline-flex h-2 w-2 rounded-full bg-info" />
            </span>
            <span class="tabular">{{ workspace.runningRuns }} 项任务采集中</span>
          </RouterLink>

          <button
            type="button"
            class="inline-flex h-9 items-center gap-2.5 rounded-full bg-surface-high px-3.5 text-[12.5px] font-medium text-on-surface-variant transition-all duration-150 hover:bg-surface-highest hover:text-on-surface focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-primary"
            aria-label="打开快捷命令搜索"
            @click="ui.openCommand()"
          >
            <Search class="h-4 w-4 shrink-0 text-primary" />
            <span class="hidden sm:inline">跳转通道或执行命令...</span>
            <kbd class="md-kbd hidden items-center gap-0.5 sm:inline-flex">
              <Command class="h-2.5 w-2.5" />K
            </kbd>
          </button>

          <!-- Mobile Theme + Account -->
          <div class="flex items-center gap-1 lg:hidden">
            <ThemeMenuPopover align="right" />

            <div ref="mobileUserMenuRef" class="relative">
              <button
                type="button"
                class="flex h-9 w-9 items-center justify-center rounded-full bg-tertiary-container text-[12px] font-bold text-on-tertiary-container focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-primary"
                :aria-label="auth.user?.username || '管理员账号'"
                @click="mobileUserMenuOpen = !mobileUserMenuOpen"
              >
                {{ (auth.user?.username || "A").slice(0, 1).toUpperCase() }}
              </button>

              <Transition name="m3-dialog">
                <div
                  v-if="mobileUserMenuOpen"
                  class="absolute right-0 top-11 z-50 w-52 rounded-[20px] border border-outline-variant/60 bg-surface-high p-2 shadow-m3-3"
                >
                  <div class="border-b border-outline-variant/50 px-3 py-2.5">
                    <div class="truncate text-[13px] font-semibold text-on-surface">
                      {{ auth.user?.username }}
                    </div>
                    <div class="mt-0.5 text-[11px] text-on-surface-variant">本机归档系统管理员</div>
                  </div>
                  <button
                    type="button"
                    class="mt-1.5 flex w-full items-center gap-2.5 rounded-[12px] px-3 py-2 text-[12.5px] font-semibold text-error hover:bg-error-container hover:text-on-error-container"
                    @click="logout"
                  >
                    <LogOut class="h-4 w-4" />
                    退出登录
                  </button>
                </div>
              </Transition>
            </div>
          </div>
        </div>
      </header>

      <!-- Active View Viewport -->
      <main
        ref="mainViewportRef"
        class="min-h-0 flex-1"
        :class="isFullHeight ? 'overflow-hidden' : 'overflow-y-auto scroll-thin'"
      >
        <RouterView v-slot="{ Component, route: viewRoute }">
          <Transition
            name="m3-page"
            mode="out-in"
            @before-leave="onPageBeforeLeave"
            @enter="onPageEnter"
          >
            <component
              :is="Component"
              v-if="Component"
              :key="viewKeyForRoute(viewRoute)"
            />
          </Transition>
        </RouterView>
      </main>

      <!-- Mobile M3 Bottom Navigation Bar -->
      <nav
        class="flex h-[68px] shrink-0 items-center justify-around border-t border-outline-variant/50 bg-surface-container px-2 lg:hidden"
        aria-label="移动端底部导航"
      >
        <RouterLink
          v-for="item in navItems"
          :key="item.to"
          :to="item.to"
          class="group flex flex-1 flex-col items-center justify-center gap-1 py-1 outline-none"
          :aria-current="isActive(item.to) ? 'page' : undefined"
        >
          <span
            class="relative flex h-8 w-14 items-center justify-center rounded-full transition-all duration-200"
            :class="
              isActive(item.to)
                ? 'bg-secondary-container text-on-secondary-container'
                : 'text-on-surface-variant group-hover:bg-on-surface/[0.06]'
            "
            :style="{ transitionTimingFunction: 'var(--md-motion-spatial)' }"
          >
            <component :is="item.icon" class="h-[19px] w-[19px]" />
            <span
              v-if="item.to === '/runs' && workspace.runningRuns > 0"
              class="absolute right-2.5 top-1 flex h-2 w-2"
            >
              <span class="absolute inline-flex h-full w-full animate-ping rounded-full bg-info opacity-80" />
              <span class="relative inline-flex h-2 w-2 rounded-full bg-info" />
            </span>
          </span>
          <span
            class="text-[11px] leading-none"
            :class="
              isActive(item.to)
                ? 'font-bold text-on-surface'
                : 'font-medium text-on-surface-variant'
            "
          >
            {{ item.shortLabel }}
          </span>
        </RouterLink>
      </nav>
    </div>
  </div>
</template>
