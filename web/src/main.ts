import { createApp } from "vue";
import { createPinia } from "pinia";
import App from "./App.vue";
import router from "./router";
import { useAuth } from "./stores/auth";
import { useUi } from "./stores/ui";
import { useWorkspace } from "./stores/workspace";
import "./style.css";

const pinia = createPinia();
useUi(pinia).initTheme();

const app = createApp(App).use(pinia).use(router);
app.mount("#app");

window.addEventListener("archive:unauthorized", () => {
  const auth = useAuth(pinia);
  const workspace = useWorkspace(pinia);
  const ui = useUi(pinia);
  auth.user = null;
  workspace.reset();
  ui.closeCommand();
  if (router.currentRoute.value.path !== "/login") {
    void router.push("/login");
  }
});
