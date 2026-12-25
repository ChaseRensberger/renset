export const repository = "https://github.com/ChaseRensberger/renset";
export const latestRelease = `${repository}/releases/latest`;

export async function fetchLatestRelease(signal) {
  try {
    const response = await fetch(
      "https://api.github.com/repos/ChaseRensberger/renset/releases/latest",
      { signal },
    );
    if (!response.ok) return null;
    const release = await response.json();
    const tag = release?.tag_name;
    if (
      typeof tag !== "string" ||
      !/^v\d+\.\d+\.\d+$/.test(tag) ||
      release.draft ||
      release.prerelease
    )
      return null;
    return {
      tag,
      url: `${repository}/releases/tag/${tag}`,
      downloads: `${repository}/releases/download/${tag}`,
    };
  } catch {
    return null;
  }
}
