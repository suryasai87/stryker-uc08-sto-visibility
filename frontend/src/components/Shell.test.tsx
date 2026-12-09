import { fireEvent, render, screen } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import { describe, expect, it } from "vitest";
import { AppContext } from "../lib/context";
import { ME } from "../test/render";
import Shell, { NAV } from "./Shell";

function renderShell(me = ME) {
  return render(
    <AppContext.Provider value={{ me, version: 0, bump: () => {}, setViewAs: () => {}, theme: "dark", toggleTheme: () => {} }}>
      <MemoryRouter><Shell><div>page</div></Shell></MemoryRouter>
    </AppContext.Provider>,
  );
}

describe("Shell", () => {
  it("puts How It Works first and persists the sidebar collapse", () => {
    expect(NAV[0].label).toBe("How It Works");
    renderShell();
    fireEvent.click(screen.getByTestId("sidebar-toggle"));
    expect(localStorage.getItem("uc08.sidebarCollapsed")).toBe("1");
  });

  it("offers View as only to admins", () => {
    renderShell();
    expect(screen.getByTestId("view-as")).toBeInTheDocument();
    renderShell({ ...ME, roles: ["plant_ops"], is_admin: false });
    expect(screen.getAllByTestId("view-as")).toHaveLength(1);
  });
});
