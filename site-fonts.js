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

  const expected = new Set(fonts.map(({ file }) => file));
  const files = unzipSync(bytes, {
    filter: ({ name }) => name.startsWith(`${archive}/`) && /\.(woff2|txt|md)$/.test(name),
  });
  const assets = new Map();
  for (const [path, data] of Object.entries(files)) {
    const relative = path.slice(archive.length + 1);
    const file = relative.split("/").at(-1);
    if (expected.has(file)) {
      if (assets.has(file) || new TextDecoder().decode(data.subarray(0, 4)) !== "wOF2")
        throw new Error(`Duplicate or invalid ${file}`);
      assets.set(file, data);
    } else if (/^(?:Licenses\/(?:Icons\/)?|licenses\/)?[\w.-]+\.(txt|md)$/.test(relative)) {
      assets.set(relative, data);
    }
  }
  for (const file of expected) if (!assets.has(file)) throw new Error(`Missing ${file}`);
  const legacy = archive === "Renset" && assets.has("NERD-FONTS.md");
  const notices = legacy
    ? ["figtree-OFL.txt", "sourceserif4-OFL.txt", "openmono-OFL.txt", "NERD-FONTS.md"]
    : [
        "Licenses/Sans-OFL.txt",
        "Licenses/Serif-OFL.txt",
        "Licenses/Mono-OFL.txt",
        "Licenses/Icons.md",
      ];
  for (const file of notices) if (!assets.get(file)?.length) throw new Error(`Missing ${file}`);
  const index = new TextDecoder().decode(assets.get(notices.at(-1)));
  const icons = new Set(
    [...index.matchAll(/`((?:Icons|licenses)\/[\w.-]+\.txt)`/g)].map((m) => m[1]),
  );
  if (icons.size !== 16) throw new Error("Incomplete icon license index");
  for (const icon of icons) {
    const path = legacy ? icon : `Licenses/${icon}`;
    if (!assets.get(path)?.length) throw new Error(`Missing ${path}`);
  }
  return assets;
}

if (import.meta.main) {
  const assets = await siteFonts();
  for (const [file, data] of assets) await Bun.write(`dist/fonts/${file}`, data);
  console.log(`Installed ${assets.size} verified web fonts and license files`);
}
