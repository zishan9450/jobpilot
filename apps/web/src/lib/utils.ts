import { clsx, type ClassValue } from "clsx";
import { twMerge } from "tailwind-merge";

export function cn(...inputs: ClassValue[]) {
  return twMerge(clsx(inputs));
}

export function minuteKey(prefix: string, id: string) {
  const now = new Date();
  const stamp = now.toISOString().slice(0, 16).replace(/[-:T]/g, "");
  return `${prefix}:${id}:${stamp}`;
}
