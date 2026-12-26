import { readdirSync, readFileSync, statSync } from "node:fs";
import { execFileSync } from "node:child_process";
import { fonts } from "./src/fonts.js";

const modified = (path) => statSync(path, { throwIfNoEntry: false })?.mtimeMs ?? 0;
const inputs = readdirSync("sources", { recursive: true }).filter((file) =>
  /\.(ttf|txt|woff2|md)$/.test(file),
);
const source = Math.max(
  modified("build.py"),
  modified("glyphs.py"),
  modified("verify.py"),
  modified("sources/fonts.sha256"),
  modified("requirements.txt"),
  ...inputs.map((file) => modified(`sources/${file}`)),
);
const files = fonts.map(({ file }) => `public/fonts/${file}`);

files.push(
  "public/fonts/Renset.zip",
  "public/fonts/RensetSans.zip",
  "public/fonts/RensetSerif.zip",
  "public/fonts/RensetMono.zip",
  "public/fonts/RensetMonoNerd.zip",
  "public/fonts/RensetWeb.zip",
  "public/fonts/openmono-OFL.txt",
  "public/fonts/NERD-FONTS.md",
  "public/fonts/figtree-OFL.txt",
  "public/fonts/sourceserif4-OFL.txt",
);
const missingLicense = inputs
  .filter((file) => file.includes("/licenses/"))
  .some((file) => !modified("public/fonts/" + file.split("/").slice(1).join("/")));
const tag = process.env.GITHUB_REF_TYPE === "tag" ? process.env.GITHUB_REF_NAME : "";
if (
  !modified("release/.tag") ||
  readFileSync("release/.tag", "utf8") !== tag ||
  missingLicense ||
  files.some((file) => modified(file) < source)
) {
  execFileSync("bun", ["run", "fonts"], { stdio: "inherit" });
}
