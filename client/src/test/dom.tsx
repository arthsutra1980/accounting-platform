/**
 * TEST HELPERS ONLY — mount a component with a fresh React Query client and
 * drive its inputs the way React listens for them.
 */
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { act } from "react";
import { createRoot, type Root } from "react-dom/client";

(
  globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }
).IS_REACT_ACT_ENVIRONMENT = true;

let root: Root | null = null;
export let host: HTMLDivElement;

/** Let promises (and React Query) settle. */
export const flush = () =>
  act(async () => {
    for (let i = 0; i < 5; i++) await new Promise((r) => setTimeout(r, 0));
  });

export async function mount(ui: React.ReactNode) {
  unmount();
  host = document.createElement("div");
  document.body.appendChild(host);
  root = createRoot(host);
  const qc = new QueryClient({
    defaultOptions: { queries: { retry: false }, mutations: { retry: false } },
  });
  act(() =>
    root!.render(<QueryClientProvider client={qc}>{ui}</QueryClientProvider>)
  );
  await flush();
}

export function unmount() {
  if (root) act(() => root!.unmount());
  root = null;
  host?.remove();
}

export const $ = <T extends HTMLElement>(selector: string) =>
  host.querySelector<T>(selector);
export const field = <T extends HTMLElement>(name: string) =>
  $<T>(`[name="${name}"]`)!;

export const button = (label: string, within: ParentNode = host) =>
  [...within.querySelectorAll("button")].find((b) =>
    b.textContent?.trim().startsWith(label)
  );

export async function click(el: HTMLElement | undefined | null) {
  if (!el) throw new Error("nothing to click");
  act(() => el.click());
  await flush();
}

function setValue(
  el: HTMLInputElement | HTMLSelectElement | HTMLTextAreaElement,
  value: string
) {
  const proto = Object.getPrototypeOf(el);
  Object.getOwnPropertyDescriptor(proto, "value")!.set!.call(el, value);
}

export async function type(nameOrEl: string | HTMLInputElement, value: string) {
  const el =
    typeof nameOrEl === "string" ? field<HTMLInputElement>(nameOrEl) : nameOrEl;
  act(() => {
    setValue(el, value);
    el.dispatchEvent(new Event("input", { bubbles: true }));
  });
  await flush();
}

export async function choose(name: string, value: string) {
  const el = field<HTMLSelectElement>(name);
  act(() => {
    setValue(el, value);
    el.dispatchEvent(new Event("change", { bubbles: true }));
  });
  await flush();
}

export async function submit(form: HTMLFormElement | null) {
  if (!form) throw new Error("no form");
  act(() => {
    form.dispatchEvent(
      new Event("submit", { bubbles: true, cancelable: true })
    );
  });
  await flush();
}
