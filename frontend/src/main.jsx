import React from "react";
import { createRoot } from "react-dom/client";
import { BrowserRouter } from "react-router-dom";
// Fonts are bundled (no Google Fonts request): Big Shoulders = forecourt-sign headlines, Newsreader = newspaper text.
import "@fontsource-variable/big-shoulders-display/wght";
import "@fontsource-variable/newsreader/opsz";
import "@fontsource-variable/newsreader/opsz-italic";
import "@fontsource/noto-naskh-arabic/400";
import "@fontsource/noto-naskh-arabic/700";
import App from "./App.jsx";
import "./styles.css";

createRoot(document.getElementById("root")).render(
  <React.StrictMode>
    <BrowserRouter>
      <App />
    </BrowserRouter>
  </React.StrictMode>
);