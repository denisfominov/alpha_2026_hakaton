import { texts } from "./texts";

const short = new Intl.NumberFormat("ru-RU", { maximumFractionDigits: 1 });
const integers = new Intl.NumberFormat("ru-RU");

export function rubles(value: number | null) {
  if (value === null) return texts.noData;
  if (value >= 1e9) return `${short.format(value / 1e9)} ${texts.units.billion}`;
  if (value >= 1e6) return `${short.format(value / 1e6)} ${texts.units.million}`;
  return `${integers.format(value)} ${texts.units.rub}`;
}

export const count = (value: number) => integers.format(value);

const INDEX_BUILDING = "index is still being built";
const NO_KEY = "LLM_API_KEY";
const BUDGET = "daily budget is used up";

export function serverError(message: string | null) {
  if (message?.includes(INDEX_BUILDING)) return texts.preparing;
  if (message?.includes(NO_KEY)) return texts.feed.noKey;
  if (message?.includes(BUDGET)) return texts.budget;
  return message ?? "";
}
