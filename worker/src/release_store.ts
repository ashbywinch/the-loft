/** Resolving and reading the newest complete read-model release from R2. */

import { R2Bucket } from "./r2";

export interface ReleaseManifestFile {
  sha256: string;
  size: number;
}

export interface ReleaseManifest {
  schema: number;
  release: string;
  seq: number;
  published_at: string;
  files: Record<string, ReleaseManifestFile>;
  content?: string[];
}

const REL_PREFIX = "releases/";
const MANIFEST = "manifest.json";

function validateManifest(raw: unknown): ReleaseManifest {
  if (raw === null || typeof raw !== "object" || Array.isArray(raw)) {
    throw new Error("release manifest is not a JSON object");
  }
  const value = raw as Record<string, unknown>;
  const files = value.files;
  if (typeof value.schema !== "number" || typeof value.release !== "string" || !value.release.trim()) {
    throw new Error("release manifest is missing schema or release");
  }
  if (typeof value.seq !== "number" || typeof value.published_at !== "string" || !value.published_at.trim()) {
    throw new Error("release manifest is missing seq or published_at");
  }
  if (files === null || typeof files !== "object" || Array.isArray(files)) {
    throw new Error("release manifest has no files map");
  }
  for (const [path, entry] of Object.entries(files as Record<string, unknown>)) {
    if (
      !path ||
      path.startsWith("/") ||
      path.split("/").includes("..") ||
      entry === null ||
      typeof entry !== "object" ||
      Array.isArray(entry) ||
      typeof (entry as Record<string, unknown>).sha256 !== "string" ||
      typeof (entry as Record<string, unknown>).size !== "number"
    ) {
      throw new Error(`release manifest has an invalid file entry: ${path}`);
    }
  }
  return value as unknown as ReleaseManifest;
}

export class PublishedRelease {
  constructor(
    private readonly bucket: R2Bucket,
    readonly folder: string,
    readonly manifest: ReleaseManifest,
  ) {}

  async read(path: string): Promise<string | null> {
    if (path !== MANIFEST && !(path in this.manifest.files)) {
      return null;
    }
    const object = await this.bucket.get(this.folder + path);
    return object ? object.text() : null;
  }
}

export class ReleaseStore {
  constructor(private readonly bucket: R2Bucket) {}

  async current(): Promise<PublishedRelease | null> {
    const folders = await this.folders();
    for (const folder of folders) {
      const object = await this.bucket.get(folder + MANIFEST);
      if (!object) {
        continue;
      }
      let raw: unknown;
      try {
        raw = await object.json();
      } catch {
        throw new Error(`release manifest ${folder}${MANIFEST} is not valid JSON`);
      }
      return new PublishedRelease(this.bucket, folder, validateManifest(raw));
    }
    return null;
  }

  private async folders(): Promise<string[]> {
    const folders = new Set<string>();
    let cursor: string | undefined;
    do {
      const page = await this.bucket.list({ prefix: REL_PREFIX, delimiter: "/", cursor });
      for (const prefix of page.delimitedPrefixes ?? []) {
        folders.add(prefix);
      }
      if (!page.truncated) {
        break;
      }
      cursor = page.cursor;
    } while (cursor);
    return [...folders].sort().reverse();
  }
}
