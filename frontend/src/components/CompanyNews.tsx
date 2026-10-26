import { useEffect, useState } from "react";
import { getCompanyNews, getReference, type CompanyNews } from "../api";
import { serverError } from "../format";
import { factorLabel } from "../profileText";
import { texts } from "../texts";
import { ExternalLink } from "./Claims";

const date = new Intl.DateTimeFormat("ru-RU", { day: "numeric", month: "long", hour: "2-digit", minute: "2-digit" });

type Load = { kind: "loading" } | { kind: "ok"; items: CompanyNews[] } | { kind: "error"; message: string };

export function CompanyNewsList({ companyId, version }: { companyId: string; version: number }) {
  const t = texts.news;
  const [load, setLoad] = useState<Load>({ kind: "loading" });
  const [industries, setIndustries] = useState<Record<string, string>>({});

  useEffect(() => {
    let active = true;
    setLoad({ kind: "loading" });
    getCompanyNews(companyId)
      .then((items) => active && setLoad({ kind: "ok", items }))
      .catch((error: Error) => active && setLoad({ kind: "error", message: serverError(error.message) }));
    return () => {
      active = false;
    };
  }, [companyId, version]);

  useEffect(() => {
    getReference()
      .then((reference) => setIndustries(Object.fromEntries(reference.industries.map((i) => [i.industry, i.name]))))
      .catch(() => setIndustries({}));
  }, []);

  const industry = (key: string) => industries[key] ?? key;

  return (
    <section className="widget">
      <h3>{t.title}</h3>
      <p className="muted small">{t.hint}</p>
      {load.kind === "loading" && <p className="muted">{t.loading}</p>}
      {load.kind === "error" && <p className="error-text">{load.message}</p>}
      {load.kind === "ok" && load.items.length === 0 && <p className="muted">{t.empty}</p>}
      {load.kind === "ok" && load.items.length > 0 && (
        <ul className="insight-list">
          {load.items.map((n) => (
            <li key={n.news_id} className="insight-card">
              <div className="insight-meta">
                <span className={`tag ${n.status === "insight" ? "tag-fact" : "prov-model"}`}>{t.status[n.status]}</span>
                <span className="muted small">
                  {n.published_at ? `${date.format(new Date(n.published_at))} · ` : ""}
                  {(n.sources.length ? n.sources : [n.source]).join(", ")}
                </span>
              </div>
              <h4>{n.url ? <ExternalLink url={n.url} label={n.title} /> : n.title}</h4>
              <div className="chips">
                <span className="muted small">{t.why}:</span>
                {n.factors.map((f) => <span key={f} className="chip">{factorLabel(f, { industry })}</span>)}
              </div>
              {n.insight_id && <p className="small"><a href={`#/insight/${n.insight_id}`}>{t.open}</a></p>}
            </li>
          ))}
        </ul>
      )}
    </section>
  );
}
