import { useEffect, useState } from "react";

export type Route = {
  /** Path segments without the leading "#/" e.g. ["invoices", "FB-1"]. */
  segments: string[];
  params: URLSearchParams;
  /** True for the public browser-only demo (#demo). */
  demo: boolean;
};

function parse(hash: string): Route {
  if (hash === "#demo" || hash === "#/demo") {
    return { segments: ["demo"], params: new URLSearchParams(), demo: true };
  }
  const raw = hash.replace(/^#\/?/, "");
  const [path, query = ""] = raw.split("?");
  const segments = path.split("/").filter(Boolean).map((part) => decodeURIComponent(part));
  return { segments, params: new URLSearchParams(query), demo: false };
}

export function useRoute(): Route {
  const [route, setRoute] = useState(() => parse(window.location.hash));
  useEffect(() => {
    const sync = () => setRoute(parse(window.location.hash));
    window.addEventListener("hashchange", sync);
    return () => window.removeEventListener("hashchange", sync);
  }, []);
  return route;
}

export function href(path: string, params?: Record<string, string | undefined | null>): string {
  const clean = path.replace(/^\/+/, "");
  const query = new URLSearchParams();
  for (const [key, value] of Object.entries(params ?? {})) {
    if (value) query.set(key, value);
  }
  const text = query.toString();
  return `#/${clean}${text ? `?${text}` : ""}`;
}

export function navigate(path: string, params?: Record<string, string | undefined | null>) {
  const target = href(path, params);
  if (window.location.hash !== target) {
    window.location.hash = target;
  }
}

/** Replace query params of the current route without adding history entries. */
export function replaceParams(params: Record<string, string | undefined | null>) {
  const route = parse(window.location.hash);
  const next = href(route.segments.map(encodeURIComponent).join("/"), params);
  window.history.replaceState(null, "", `${window.location.pathname}${window.location.search}${next}`);
  window.dispatchEvent(new HashChangeEvent("hashchange"));
}
