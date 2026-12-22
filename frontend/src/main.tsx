import { StrictMode } from "react";
import { createRoot } from "react-dom/client";
import { App } from "./App";
import { AuthProvider } from "./auth";
import { ErrorBoundary } from "./components/ErrorBoundary";
import "./styles.css";
import "./editor.css";
import "./seller.css";
import "./room.css";
import "./shop.css";
import "./landing.css";
import "./home.css";
import "./auth.css";
import "./phone.css";
import "./demo-rooms.css";
import "./theme.css";

createRoot(document.getElementById("root")!).render(
  <StrictMode>
    <AuthProvider>
      <ErrorBoundary>
        <App />
      </ErrorBoundary>
    </AuthProvider>
  </StrictMode>,
);
