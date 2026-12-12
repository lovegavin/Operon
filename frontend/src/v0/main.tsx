import { createRoot } from "react-dom/client";
import "./ui.css";
import App from "./App";
import { StudioApi } from "./api";

createRoot(document.getElementById("root")!).render(<App api={new StudioApi()} />);
