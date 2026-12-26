import "@fontsource/baloo-2/devanagari-800.css";
import "@fontsource/baloo-2/latin-700.css";
import "@fontsource/baloo-2/latin-800.css";
import "@fontsource/mukta/devanagari-400.css";
import "@fontsource/mukta/latin-400.css";
import "@fontsource/mukta/devanagari-700.css";
import "@fontsource/mukta/latin-700.css";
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
