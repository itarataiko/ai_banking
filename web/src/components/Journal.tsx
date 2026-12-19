import { amount, type JournalLine } from "../format";

interface Props {
  original?: JournalLine | null;
  reversal: JournalLine;
  corrections: JournalLine[];
  caption?: string;
}

const names = ["Correct entry", "Settlement"];

/** A correction as an accountant writes it: the wrong posting, its red reversal (POL-024), and
 * the correct entry. The account that was wrong is struck through on the original line. */
export function Journal({ original, reversal, corrections, caption }: Props) {
  const right = corrections[0];
  const wrongDebit = original && right && original.debit !== right.debit;
  const wrongCredit = original && right && original.credit !== right.credit;
  return (
    <div className="table-scroll">
      <table className="ledger journal">
        {caption ? <caption className="sr-only">{caption}</caption> : null}
        <thead>
          <tr>
            <th scope="col">Entry</th>
            <th scope="col">Debit</th>
            <th scope="col">Credit</th>
            <th scope="col" className="num">
              Amount
            </th>
          </tr>
        </thead>
        <tbody>
          {original ? (
            <tr className="original">
              <td>Original posting</td>
              <td>
                <span className={wrongDebit ? "wrong" : undefined}>{original.debit}</span>
                {wrongDebit ? <span className="sr-only"> (wrong account)</span> : null}
              </td>
              <td>
                <span className={wrongCredit ? "wrong" : undefined}>{original.credit}</span>
                {wrongCredit ? <span className="sr-only"> (wrong account)</span> : null}
              </td>
              <td className="num">
                {amount(original.amount)} {original.currency}
              </td>
            </tr>
          ) : null}
          <tr className="reversal">
            <td className="red">Red reversal</td>
            <td className="red">{reversal.debit}</td>
            <td className="red">{reversal.credit}</td>
            <td className="num red">
              {amount(reversal.amount)} {reversal.currency}
            </td>
          </tr>
          {corrections.map((c, i) => (
            <tr key={`${c.debit}-${c.credit}-${i}`}>
              <td>
                {names[i] ?? "Entry"}
                {c.operation ? <span className="muted small"> {c.operation}</span> : null}
              </td>
              <td>{c.debit}</td>
              <td>{c.credit}</td>
              <td className="num">
                {amount(c.amount)} {c.currency}
              </td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}
