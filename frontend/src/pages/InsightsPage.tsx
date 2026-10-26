import { useState } from "react";
import { CompanyNewsList } from "../components/CompanyNews";
import { CompanyPicker } from "../components/CompanyPicker";
import { Icon } from "../components/Icon";
import { InsightFeed } from "../components/InsightFeed";
import { ProfileView } from "../components/ProfileView";
import { loadSelection, roles, saveSelection, type Role, type Selection } from "../selection";
import type { Account } from "../session";
import { texts } from "../texts";

type Props = { user: Account };

function ownSelection(user: Account) {
  const selection = loadSelection();
  return selection && user.companies.some((c) => c.SYNTHETIC_U === selection.companyId) ? selection : null;
}

export function InsightsPage({ user }: Props) {
  const [selection, setSelection] = useState<Selection | null>(() => ownSelection(user));
  const accountRole = roles.find((r) => r === user.role) ?? "cfo";
  const [role, setRole] = useState<Role>(selection?.role ?? accountRole);
  const [version, setVersion] = useState(0);

  const choose = (next: Selection | null) => {
    saveSelection(next);
    setSelection(next);
  };

  return (
    <div className="content">
      <header className="page-header">
        <span className="insights-banner-icon page-icon"><Icon name="insight" size={26} /></span>
        <div>
          <h2>{texts.insightsPage.title}</h2>
          <p className="muted">{texts.insightsPage.text}</p>
        </div>
      </header>

      {selection ? (
        <>
          <section className="widget selected">
            <div>
              <span className="muted">{texts.selected.title}</span>
              <h3>{selection.companyId} · {texts.picker.roles[selection.role]}</h3>
              <p className="muted">{texts.selected.next}</p>
            </div>
            <button className="action" onClick={() => choose(null)}>{texts.selected.change}</button>
          </section>
          <InsightFeed companyId={selection.companyId} role={selection.role} onUpdated={() => setVersion((v) => v + 1)} />
          <CompanyNewsList companyId={selection.companyId} version={version} />
          <ProfileView companyId={selection.companyId} />
        </>
      ) : (
        <CompanyPicker companies={user.companies} role={role} onRole={setRole}
          onPick={(companyId) => choose({ companyId, role })} />
      )}
    </div>
  );
}
