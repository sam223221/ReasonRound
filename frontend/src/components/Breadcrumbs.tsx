import { Link } from "../lib/router";

/**
 * The way back, above a page's title: each page above this one as a link, then this page. A link goes through
 * the router, so a screen with unsaved work still asks before it lets you leave.
 */
export function Breadcrumbs({ trail, current }: { trail: { to: string; label: string }[]; current: string }) {
  return (
    <nav className="crumbs" aria-label="Breadcrumb">
      <ol>
        {trail.map((c) => (
          <li key={c.to}>
            <Link to={c.to}>{c.label}</Link>
          </li>
        ))}
        <li aria-current="page">{current}</li>
      </ol>
    </nav>
  );
}
