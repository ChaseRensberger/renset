import { test } from "bun:test";
import assert from "node:assert/strict";
import { strToU8, zipSync } from "fflate";
import { fonts } from "./src/fonts.js";
import { siteFonts } from "./site-fonts.js";

for (const [archive, layout] of [
  ["Renset", "legacy"],
  ["Renset", "full"],
  ["RensetWeb", "web"],
]) {
  test(`install only web fonts and notices from ${layout} ${archive}.zip`, async () => {
    const legacy = layout === "legacy";
    const prefix = legacy ? "" : "Licenses/";
    const index = legacy ? "NERD-FONTS.md" : "Licenses/Icons.md";
    const licenses = legacy
      ? ["figtree-OFL.txt", "sourceserif4-OFL.txt", "openmono-OFL.txt"]
      : ["Sans-OFL.txt", "Serif-OFL.txt", "Mono-OFL.txt"];
    const icons = Array.from({ length: 16 }, (_, i) => `${legacy ? "licenses" : "Icons"}/${i}.txt`);
    const entries = {
      [`${archive}/${index}`]: strToU8(icons.map((path) => `\`${path}\``).join("\n")),
      [`${archive}/static/Other.ttf`]: strToU8("desktop"),
      [`${archive}/../outside.txt`]: strToU8("outside"),
    };
    for (const path of [...licenses, ...icons])
      entries[`${archive}/${prefix}${path}`] = strToU8("credits");
    for (const { family, file } of fonts) {
      const group = family.slice(6).replace("MonoNerd", "Mono Nerd");
      const folder = layout === "legacy" ? "web" : layout === "full" ? `${group}/Web` : group;
      entries[`${archive}/${folder}/${file}`] = strToU8("wOF2");
    }
    const install = (missing, replacement) => {
      const files = { ...entries };
      if (missing) {
        if (replacement) files[`${archive}/${missing}`] = strToU8(replacement);
        else delete files[`${archive}/${missing}`];
      }
      const zip = zipSync(files);
      const manifest = strToU8(
        `${Bun.SHA256.hash(zip, "hex")}  ${archive}.zip\n${"0".repeat(64)}  RensetMono.zip`,
      );
      return siteFonts((name) => {
        if (name === "checksums.txt") return manifest;
        assert.equal(name, `${archive}.zip`);
        return zip;
      });
    };
    const assets = await install();
    assert.equal(assets.size, 40);
    assert.ok(assets.has(index));
    assert.ok(assets.has(`${prefix}${icons[0]}`));
    await assert.rejects(install(prefix + icons[0]), /Missing .*0\.txt/);
    for (const license of licenses)
      await assert.rejects(install(prefix + license), /Missing .*OFL\.txt/);
    await assert.rejects(install(index), /Missing/);
    await assert.rejects(install(index, "Incomplete index"), /Incomplete icon license index/);
  });
}

test("reject a corrupt web archive without falling back to the full archive", async () => {
  const manifest = strToU8(`${"0".repeat(64)}  Renset.zip\n${"1".repeat(64)}  RensetWeb.zip`);
  await assert.rejects(
    siteFonts((name) => (name === "checksums.txt" ? manifest : new Uint8Array())),
    /Checksum mismatch for RensetWeb.zip/,
  );
});
