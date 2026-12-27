import React from "react";
import { createRoot } from "react-dom/client";
import Home from "./Home.jsx";
import "./globals.css";
import { fonts } from "./fonts.js";

for (const { family, file, weight, style } of fonts) {
  document.fonts.add(
    new FontFace(family, `url(/fonts/${file})`, { weight, style, display: "swap" }),
  );
}

createRoot(document.getElementById("root")).render(<Home />);
