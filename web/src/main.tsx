import "@fontsource-variable/anek-latin/wght.css";
import "@fontsource-variable/anek-devanagari/wght.css";
import { StrictMode } from "react";
import { createRoot } from "react-dom/client";
import { App } from "./App";
import { Voice } from "./Voice";
import "./style.css";
import "./voice.css";

createRoot(document.getElementById("root")!).render(
  <StrictMode>
    {/* The Windows app opens its small window with ?app */}
    {new URLSearchParams(location.search).has("app") ? <Voice /> : <App />}
  </StrictMode>,
);
