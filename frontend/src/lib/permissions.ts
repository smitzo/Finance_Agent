import type { Role } from "../types";

export type Permission =
  | "read"
  | "bills:write"
  | "bills:reaudit"
  | "bills:review"
  | "bills:delete"
  | "shipments:write"
  | "records:write"
  | "records:delete"
  | "team:manage"
  | "settings:manage"
  | "workspace:admin";

const VIEWER: Permission[] = ["read"];
const USER: Permission[] = [...VIEWER, "bills:write", "shipments:write"];
const MANAGER: Permission[] = [...USER, "bills:reaudit", "bills:review", "records:write", "records:delete"];
const ADMIN: Permission[] = [...MANAGER, "bills:delete", "team:manage", "settings:manage", "workspace:admin"];

// Mirrors the API's role checks (app/auth.py); the API stays the authority.
const grants: Record<Role, Permission[]> = { viewer: VIEWER, user: USER, manager: MANAGER, admin: ADMIN };

export function can(role: Role | undefined | null, permission: Permission): boolean {
  if (!role) return false;
  return (grants[role] ?? VIEWER).includes(permission);
}

/**
 * The public demo login lands every visitor in one shared workspace as admin.
 * They may look at everything, but the API refuses changes that every other
 * visitor would see (app/auth.py require_workspace_owner).
 */
export const DEMO_READ_ONLY: Permission[] = ["team:manage", "settings:manage"];
export const DEMO_READ_ONLY_NOTE = "Read-only in the shared demo workspace. Create your own workspace to change this.";

/** Demo sessions are the only app sessions without a database user ("bootstrap:<name>"). */
export function isDemoUserId(id: string | undefined | null): boolean {
  return Boolean(id && id.startsWith("bootstrap:"));
}

export const ROLES: Role[] = ["viewer", "user", "manager", "admin"];

export const roleLabels: Record<Role, string> = {
  admin: "Workspace admin",
  manager: "Manager",
  user: "User",
  viewer: "Viewer",
};

export const roleDescriptions: Record<Role, string> = {
  admin: "Everything, plus the team, company settings, single sign-on and deleting invoices.",
  manager: "Decides exceptions and disputes, re-audits, and maintains carriers, contracts and shipments.",
  user: "Enters invoices, shipments and BOLs, and corrects held invoices.",
  viewer: "Reads invoices, records and analytics.",
};
