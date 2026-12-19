// Shared vocabulary and number formats, so every screen names things the same way.

export const BRANCHES: Record<string, string> = {
  B01: "Kyiv Head Office",
  B02: "Kyiv Podil",
  B03: "Lviv",
  B04: "Kharkiv",
  B05: "Odesa",
};

export const FAMILIES: Record<string, string> = {
  cash: "cash",
  transfers: "transfer",
  interbranch: "interbranch",
  cards: "card",
  fees: "fee",
  deposits: "deposit",
  loans: "loan",
  payroll: "payroll",
  expenses: "administrative expense",
};

export const KINDS: Record<string, string> = {
  wrong_correspondence: "Wrong accounts",
  missing_field: "Missing detail",
  limit_exceeded: "Over the limit",
};

export const ROLES: Record<string, string> = {
  accountant: "Accountant",
  chief_accountant: "Chief Accountant",
  admin: "Administrator",
};

const integer = new Intl.NumberFormat("en-GB");
const money = new Intl.NumberFormat("en-GB", { minimumFractionDigits: 2, maximumFractionDigits: 2 });

export function count(n: number): string {
  return integer.format(n);
}

export function amount(value: string | number): string {
  return money.format(Number(value));
}

export function usd(value: number): string {
  if (value === 0) return "$0";
  if (value < 0.01) return `$${value.toFixed(4)}`;
  return `$${value.toFixed(2)}`;
}

export function day(iso: string): string {
  return new Date(`${iso.slice(0, 10)}T12:00:00`).toLocaleDateString("en-GB", {
    day: "numeric",
    month: "long",
    year: "numeric",
  });
}

export function moment(iso: string): string {
  return new Date(iso).toLocaleString("en-GB", {
    day: "numeric",
    month: "short",
    hour: "2-digit",
    minute: "2-digit",
  });
}

export function today(): string {
  const d = new Date();
  const local = new Date(d.getTime() - d.getTimezoneOffset() * 60000);
  return local.toISOString().slice(0, 10);
}

export interface JournalLine {
  debit: string;
  credit: string;
  amount: string;
  currency: string;
  operation?: string;
}

/** "debit 2600 credit 3739 18003.71 UAH (transfer_out_business)" from a draft summary. */
export function parseLine(text: string): JournalLine | null {
  const m = /debit (\S+) credit (\S+) (-?[\d.]+) ([A-Z]{3})(?: \((\w+)\))?/.exec(text);
  if (!m) return null;
  return {
    debit: m[1] ?? "",
    credit: m[2] ?? "",
    amount: m[3] ?? "",
    currency: m[4] ?? "",
    ...(m[5] ? { operation: m[5] } : {}),
  };
}

/** Splits an answer into text and the citations written into it, e.g. [POL-008 v1, 2.3]. */
export function withCitations(
  text: string,
): ({ text: string } | { doc: string; version: number; sections: string[]; label: string })[] {
  const parts: ({ text: string } | { doc: string; version: number; sections: string[]; label: string })[] = [];
  const pattern = /\[([A-Z]+-\d+) v(\d+), ([^\]]+)\]/g;
  let last = 0;
  for (const m of text.matchAll(pattern)) {
    if (m.index > last) parts.push({ text: text.slice(last, m.index) });
    parts.push({
      doc: m[1] ?? "",
      version: Number(m[2]),
      sections: (m[3] ?? "").split(",").map((s) => s.trim()),
      label: `${m[1]} v${m[2]}, ${m[3]}`,
    });
    last = m.index + m[0].length;
  }
  if (last < text.length) parts.push({ text: text.slice(last) });
  return parts;
}
