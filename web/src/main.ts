import { createApp } from "vue";
import { createPinia } from "pinia";
import App from "./App.vue";
import router from "./router";
import "./style.css";

const pinia = createPinia();
const app = createApp(App).use(pinia).use(router);
app.mount("#app");

window.addEventListener("archive:unauthorized", async () => {
  const { useAuth } = await import("./stores/auth");
  const auth = useAuth(pinia);
  auth.user = null;
  if (router.currentRoute.value.path !== "/login") router.push("/login");
});
