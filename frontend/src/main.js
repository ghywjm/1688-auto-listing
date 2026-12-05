import { createApp } from "vue";
import App from "./App.vue";
import UiIcon from "./components/UiIcon.vue";
import { router } from "./router.js";
import "./assets/styles/shared.css";
import "./assets/styles/studio.css";

createApp(App).component("UiIcon", UiIcon).use(router).mount("#app");
