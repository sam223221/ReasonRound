import "@fontsource/atkinson-hyperlegible-next/400.css";
import "@fontsource/atkinson-hyperlegible-next/500.css";
import "@fontsource/atkinson-hyperlegible-next/600.css";
import "@fontsource/atkinson-hyperlegible-next/700.css";
import "@fontsource/atkinson-hyperlegible-next/800.css";
import "@fontsource/jetbrains-mono/400.css";
import "@fontsource/jetbrains-mono/600.css";
import "./styles/tokens.css";
import "./styles/base.css";
import "./styles/entry.css";
import "./styles/student.css";
import "./styles/lessons.css";
import "./styles/room.css";
import "./styles/exercises.css";
import "./styles/summary.css";
import { createRoot } from "react-dom/client";
import { App } from "./App";

// No StrictMode: its double-mounted effects would record every visit twice.
createRoot(document.getElementById("root")!).render(<App />);
