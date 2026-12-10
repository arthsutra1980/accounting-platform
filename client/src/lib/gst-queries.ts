"use client";

/** React Query hooks for the GST page (plan 0018 C4). Keys sit under ["books", companyId]. */
import type { RegisterDirection } from "@/lib/api";
import * as api from "@/lib/api";
import { useCompanyQuery } from "@/lib/books-queries";

/** C-C2; fyId null/"" → the server's current FY. */
export const useGstPeriods = (fyId: string | null) =>
  useCompanyQuery(["gst-periods", fyId || null], () => api.getGstPeriods(fyId));

/** The report hooks wait for a period (the picker resolves one from /gst/periods). */
export const useGstr1 = (period: string, enabled = true) =>
  useCompanyQuery(["gst-gstr1", period], () => api.getGstr1(period), !!period && enabled);

export const useGstr3b = (period: string, enabled = true) =>
  useCompanyQuery(["gst-gstr3b", period], () => api.getGstr3b(period), !!period && enabled);

/** The same return with ITC from the latest reconciliation run; 409 = no run
 *  (an expected answer: shown inline, never toasted, not retried). */
export const useGstr3bRecon = (period: string) =>
  useCompanyQuery(
    ["gst-gstr3b", period, "reconciliation"],
    () => api.getGstr3b(period, "reconciliation"),
    !!period,
    [409]
  );

export const useGstRegister = (
  dir: RegisterDirection,
  q: { period: string; partyLedgerId: string; gstRate: string },
  enabled = true
) =>
  useCompanyQuery(
    ["gst-register", dir, q.period, q.partyLedgerId || null, q.gstRate || null],
    () => api.getGstRegister(dir, q),
    !!q.period && enabled
  );

export const useGstExceptions = (period: string) =>
  useCompanyQuery(["gst-exceptions", period], () => api.getGstExceptions(period), !!period);
