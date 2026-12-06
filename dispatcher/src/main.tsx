import { StrictMode } from "react";
import { createRoot } from "react-dom/client";

import { cssVariables } from "../../contracts/src/design";
import App from "./App.tsx";
import "./index.css";

// Shared design tokens → CSS variables, so the console and the driver app use the same palette.
for (const [name, value] of Object.entries(cssVariables())) {
  document.documentElement.style.setProperty(name, value);
}

createRoot(document.getElementById("root")!).render(
  <StrictMode>
    <App />
  </StrictMode>,
);
