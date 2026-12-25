import { unzipSync } from "fflate";
import { fonts } from "./src/fonts.js";
import { latestRelease } from "./src/release.js";

async function load(name) {
  if (process.env.RENSET_LOCAL_RELEASE === "1") {
    return Bun.file(
      name === "checksums.txt" ? ".goreleaser/checksums.txt" : `public/fonts/${name}`,
    ).bytes();
  }
  const response = await fetch(`${latestRelease}/download/${name}`, {
    signal: AbortSignal.timeout(120000),
  });
  if (!response.ok) throw new Error(`Could not download ${name}: HTTP ${response.status}`);
  return response.bytes();
}

export async function siteFonts(read = load) {
  const manifest = new TextDecoder().decode(await read("checksums.txt"));
  const archive = manifest.includes("RensetWeb.zip") ? "RensetWeb" : "Renset";
  const name = `${archive}.zip`;
  const checksum = manifest
    .split(/\r?\n/)
    .find((line) => line.endsWith(`  ${name}`))
    ?.split(" ")[0];
  if (!checksum) throw new Error(`Missing checksum for ${name}`);
  const bytes = await read(name);
  if (Bun.SHA256.hash(bytes, "hex") !== checksum) throw new Error(`Checksum mismatch for ${name}`);

  const expected = fonts
    .filter(({ family }) => family.startsWith("Renset"))
    .map(({ file }) => file);
  const files = unzipSync(bytes, {
    filter: ({ name }) =>
      name.startsWith(`${archive}/web/`) || name.endsWith(".txt") || name.endsWith(".md"),
  });
  const assets = new Map();
  for (const file of expected) {
    const data = files[`${archive}/web/${file}`];
    if (!data || new TextDecoder().decode(data.subarray(0, 4)) !== "wOF2")
      throw new Error(`Missing or invalid ${file}`);
    assets.set(file, data);
  }
  for (const [path, data] of Object.entries(files)) {
    const file = path.slice(archive.length + 1);
    if (path.startsWith(`${archive}/`) && /^(?:licenses\/)?[\w.-]+\.(txt|md)$/.test(file))
      assets.set(file, data);
  }
  return assets;
}

if (import.meta.main) {
  const assets = await siteFonts();
  for (const [file, data] of assets) await Bun.write(`dist/fonts/${file}`, data);
  console.log(`Installed ${assets.size} verified web fonts and license files`);
}
