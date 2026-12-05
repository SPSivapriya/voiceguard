import type { ReactElement } from "react";
import { render, type RenderOptions } from "@testing-library/react";
import { MemoryRouter, Route, Routes } from "react-router-dom";

interface RenderWithRouterOptions extends Omit<RenderOptions, "wrapper"> {
  route?: string;
  path?: string;
  extraRoutes?: { path: string; element: ReactElement }[];
}

export function renderWithRouter(
  ui: ReactElement,
  { route = "/", path = "*", extraRoutes = [], ...options }: RenderWithRouterOptions = {},
) {
  return render(
    <MemoryRouter initialEntries={[route]}>
      <Routes>
        <Route path={path} element={ui} />
        {extraRoutes.map((extra) => (
          <Route key={extra.path} path={extra.path} element={extra.element} />
        ))}
      </Routes>
    </MemoryRouter>,
    options,
  );
}
