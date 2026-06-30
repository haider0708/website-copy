import pino from "pino";
import type { LogLevel } from "./types/index.js";

export function createLogger(level: LogLevel = "info") {
  return pino({
    level
  });
}
