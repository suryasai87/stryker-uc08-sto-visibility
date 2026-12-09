import { createContext } from "react";

export interface Me {
  email: string;
  roles: string[];
  effective_roles: string[];
  primary_role: string;
  role_label: string;
  is_admin: boolean;
  view_as: string | null;
  roles_source: string;
  permissions: Record<string, boolean>;
  roles_catalog: Record<string, string>;
}

export interface AppState {
  me: Me | null;
  version: number;
  bump: () => void;
  setViewAs: (role: string | null) => void;
  theme: "dark" | "light";
  toggleTheme: () => void;
}

export const AppContext = createContext<AppState>({
  me: null, version: 0, bump: () => {}, setViewAs: () => {}, theme: "dark", toggleTheme: () => {},
});
