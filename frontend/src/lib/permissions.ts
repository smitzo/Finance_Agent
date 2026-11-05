import type { Role } from "../types";

export type Permission =
  | "read"
  | "bills:write"
  | "bills:review"
  | "records:write"
  | "records:delete"
  | "team:manage"
  | "settings:manage"
  | "workspace:admin";

const grants: Record<Role, Permission[]> = {
  viewer: ["read"],
  reviewer: ["read", "bills:write", "bills:review", "records:write"],
  admin: ["read", "bills:write", "bills:review", "records:write", "records:delete", "team:manage", "settings:manage", "workspace:admin"],
  demo_admin: ["read", "bills:write", "bills:review", "records:write", "records:delete", "team:manage", "settings:manage", "workspace:admin"],
};

export function can(role: Role | undefined | null, permission: Permission): boolean {
  if (!role) return false;
  return (grants[role] ?? grants.viewer).includes(permission);
}

export const roleLabels: Record<Role, string> = {
  admin: "Admin",
  reviewer: "Reviewer",
  viewer: "Viewer",
  demo_admin: "Demo admin",
};
