import { count } from "../format";

/** Today's model tokens against the user's budget. */
export function Meter({ used, limit }: { used: number; limit: number }) {
  const share = limit > 0 ? Math.min(used / limit, 1) : 0;
  const near = share >= 0.8;
  return (
    <div className={`meter${near ? " near" : ""}`}>
      <span>
        {count(used)} of {count(limit)} tokens today
        {near ? <strong> {share >= 1 ? "Budget used up" : "Almost used up"}</strong> : null}
      </span>
      <div
        className="track"
        role="meter"
        aria-valuemin={0}
        aria-valuemax={limit}
        aria-valuenow={used}
        aria-label="Model tokens used today"
      >
        <div className="fill" style={{ width: `${share * 100}%` }} />
      </div>
    </div>
  );
}
