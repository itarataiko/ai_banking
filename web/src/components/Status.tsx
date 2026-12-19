const LOOK: Record<string, [string, string]> = {
  done: ["good", "Done"],
  posted: ["good", "Posted"],
  awaiting_approval: ["wait", "Waiting for approval"],
  pending_approval: ["wait", "Waiting for approval"],
  running: ["neutral", "Running"],
  failed: ["bad", "Failed"],
  rejected: ["bad", "Rejected"],
  draft: ["neutral", "Draft"],
};

export function Status({ value }: { value: string }) {
  const [tone, label] = LOOK[value] ?? ["neutral", value];
  return <span className={`status ${tone}`}>{label}</span>;
}

export function Notice({ kind = "info", children }: { kind?: "info" | "error" | "ok"; children: React.ReactNode }) {
  return (
    <p className={`notice${kind === "info" ? "" : ` ${kind}`}`} role={kind === "error" ? "alert" : "status"}>
      {children}
    </p>
  );
}
