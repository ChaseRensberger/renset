export const repository = "https://github.com/ChaseRensberger/renset";
export const latestRelease = `${repository}/releases/latest`;
export const packages = [
  { file: "Renset.zip", label: "Complete family" },
  { file: "RensetSans.zip", label: "Sans" },
  { file: "RensetSerif.zip", label: "Serif" },
  { file: "RensetMono.zip", label: "Mono" },
  { file: "RensetMonoNerd.zip", label: "Mono Nerd" },
  { file: "RensetWeb.zip", label: "Web fonts only" },
];

export function availablePackages(assets) {
  return packages.flatMap(({ file, label }) => {
    const asset = assets?.find((item) => item.name === file);
    if (assets && !asset) return [];
    const size = asset?.size > 0 ? `${(asset.size / 1e6).toFixed(1)} MB` : null;
    const hash = /^sha256:([a-f0-9]{64})$/.exec(asset?.digest)?.[1];
    return [{ file, label, size, hash }];
  });
}

export async function fetchLatestRelease(signal) {
  try {
    const response = await fetch(
      "https://api.github.com/repos/ChaseRensberger/renset/releases/latest",
      { signal },
    );
    if (!response.ok) return null;
    const release = await response.json();
    const tag = release?.tag_name;
    const assets = Array.isArray(release?.assets) ? release.assets : null;
    if (
      typeof tag !== "string" ||
      !/^v\d+\.\d+\.\d+$/.test(tag) ||
      release.draft ||
      release.prerelease ||
      (assets && !assets.some((item) => item.name === "Renset.zip"))
    )
      return null;
    return {
      tag,
      url: `${repository}/releases/tag/${tag}`,
      downloads: `${repository}/releases/download/${tag}`,
      assets,
    };
  } catch {
    return null;
  }
}
