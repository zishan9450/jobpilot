import { clsx, type ClassValue } from "clsx";
import { twMerge } from "tailwind-merge";

export function cn(...inputs: ClassValue[]) {
  return twMerge(clsx(inputs));
}

export function minuteKey(prefix: string, id: string) {
  const now = new Date();
  // Split instead of a character class so Tailwind does not treat it as a class name.
  const stamp = now.toISOString().slice(0, 16).split("T").join("").split("-").join("").split(":").join("");
  return `${prefix}:${id}:${stamp}`;
}
