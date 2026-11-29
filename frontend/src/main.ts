import { createApp } from "vue";
import App from "./App.vue";
import { detectViewer } from "./api/viewer";
import "./style.css";

import "./styles/desktop-theme.css";
import "./styles/viewer.css";

const demo = new URLSearchParams(window.location.search).get("demo") === "1";
void (demo ? Promise.resolve(null) : detectViewer()).then((viewer) =>
  createApp(App, { viewer }).mount("#app"),
);
