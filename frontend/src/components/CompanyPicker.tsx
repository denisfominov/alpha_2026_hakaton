import type { CompanySummary } from "../api";
import { rubles } from "../format";
import { roles, type Role } from "../selection";
import { texts } from "../texts";

type Props = { companies: CompanySummary[]; role: Role; onRole: (role: Role) => void; onPick: (companyId: string) => void };

export function CompanyPicker({ companies, role, onRole, onPick }: Props) {
  return (
    <div className="picker">
      <section className="widget">
        <h3>{texts.picker.roleTitle}</h3>
        <div className="segmented">
          {roles.map((r) => (
            <button key={r} className={r === role ? "segment active" : "segment"} onClick={() => onRole(r)}>
              {texts.picker.roles[r]}
            </button>
          ))}
        </div>
      </section>

      <section className="widget">
        <h3>{texts.picker.companyTitle}</h3>
        <p className="muted">{texts.picker.yourCompanies}</p>
        {companies.length === 0 && <p className="muted">{texts.picker.empty}</p>}
        {companies.length > 0 && (
          <table className="companies-table">
            <thead><tr>{texts.picker.columns.map((c) => <th key={c}>{c}</th>)}<th /></tr></thead>
            <tbody>
              {companies.map((c) => (
                <tr key={c.SYNTHETIC_U} onClick={() => onPick(c.SYNTHETIC_U)}>
                  <td><b>{c.SYNTHETIC_U}</b><div className="muted small">{texts.picker.group} {c.GROUP_ID ?? texts.noData}</div></td>
                  <td><span className="code">{c.MAINOKVED_CODE ?? "—"}</span> {c.MAINOKVED_NAME ?? texts.noData}</td>
                  <td>{c.REGION ?? texts.noData}</td>
                  <td className="number">{rubles(c.REVENUE_COMPANY)}</td>
                  <td className="number">{rubles(c.GROUP_REVENUE)}</td>
                  <td><button className="choose">{texts.picker.choose}</button></td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
      </section>
    </div>
  );
}
