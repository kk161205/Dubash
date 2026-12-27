import "@fontsource-variable/geist/wght.css";
import "@fontsource-variable/noto-sans-devanagari/wght.css";
import { StrictMode } from "react";
import { createRoot } from "react-dom/client";
import { Agent } from "./Agent";
import { App } from "./App";
import "./style.css";
import "./agent.css";

createRoot(document.getElementById("root")!).render(
  <StrictMode>
    {/* The Windows app opens its small window with ?app */}
    {new URLSearchParams(location.search).has("app") ? <Agent app /> : <App />}
  </StrictMode>,
);
