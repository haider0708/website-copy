import { mkdir, readFile, writeFile } from "node:fs/promises";
import path from "node:path";

export async function writeJsonReport(siteDir: string, name: string, data: unknown): Promise<string> {
  const reportDir = path.join(siteDir, "_reports");
  await mkdir(reportDir, { recursive: true });
  const filePath = path.join(reportDir, `${name}.json`);
  await writeFile(filePath, JSON.stringify(data, null, 2), "utf8");
  return filePath;
}

export async function readJsonReport<T>(siteDir: string, name: string): Promise<T | undefined> {
  try {
    return JSON.parse(await readFile(path.join(siteDir, "_reports", `${name}.json`), "utf8")) as T;
  } catch {
    return undefined;
  }
}
