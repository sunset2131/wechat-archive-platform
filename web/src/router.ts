import { createRouter, createWebHistory } from "vue-router";
import { useAuth } from "./stores/auth";
import AppLayout from "./layouts/AppLayout.vue";
import LoginView from "./views/LoginView.vue";
import DashboardView from "./views/DashboardView.vue";
import ChannelsView from "./views/ChannelsView.vue";
import ChannelEditorView from "./views/ChannelEditorView.vue";
import ChannelDetailView from "./views/ChannelDetailView.vue";
import RunsView from "./views/RunsView.vue";
import SettingsView from "./views/SettingsView.vue";

const router = createRouter({
  history: createWebHistory(),
  routes: [
    { path: "/login", component: LoginView, meta: { public: true } },
    {
      path: "/",
      component: AppLayout,
      children: [
        { path: "", redirect: "/dashboard" },
        { path: "dashboard", component: DashboardView },
        { path: "channels", component: ChannelsView },
        { path: "channels/new", component: ChannelEditorView },
        { path: "channels/:id/edit", component: ChannelEditorView },
        { path: "channels/:id", component: ChannelDetailView },
        { path: "runs", component: RunsView },
        { path: "settings", component: SettingsView },
      ],
    },
  ],
});

router.beforeEach(async (to) => {
  const auth = useAuth();
  if (!auth.ready) await auth.me();
  if (!to.meta.public && !auth.user) return "/login";
  if (to.path === "/login" && auth.user) return "/dashboard";
});

export default router;
