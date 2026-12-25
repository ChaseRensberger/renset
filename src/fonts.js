export const fonts = [];
for (const family of [
  "BaseSans",
  "BaseSerif",
  "RensetSans",
  "RensetSerif",
  "BaseMono",
  "RensetMono",
  "RensetMonoNerd",
]) {
  const weights = family.includes("Mono") ? ["Regular", "Medium", "SemiBold", "Bold"] : [""];
  for (const [index, label] of weights.entries()) {
    for (const italic of [false, true]) {
      const suffix = italic ? (label === "Regular" ? "Italic" : label + "Italic") : label;
      fonts.push({
        family,
        file: family + (suffix ? "-" + suffix : "") + ".woff2",
        weight: label ? String(400 + index * 100) : "300 900",
        style: italic ? "italic" : "normal",
      });
    }
  }
}
