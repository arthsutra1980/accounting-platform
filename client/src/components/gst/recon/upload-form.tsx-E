"use client";

import { Upload } from "lucide-react";
import { useState } from "react";

import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import type { ReconRun } from "@/lib/api";
import { reconRefusal, validateUpload, type UploadErrors } from "@/lib/gst-recon";
import { useCreateReconRun } from "@/lib/gst-recon-queries";

const LABEL = "block text-[12px] font-semibold text-muted";
const ERR = "mt-1 text-[12px] text-danger-fg";

/**
 * Upload a portal Excel for the chosen period (D-C6). Only GSTR-2A for now:
 * 2B arrives with Phase F, so the source is fixed and shown, not chosen.
 */
export function UploadForm({
  period,
  onCreated,
}: {
  period: string;
  onCreated: (run: ReconRun) => void;
}) {
  const create = useCreateReconRun();
  const [file, setFile] = useState<File | null>(null);
  const [tolerance, setTolerance] = useState("");
  const [window, setWindow] = useState("");
  const [errors, setErrors] = useState<UploadErrors>({});
  const [failure, setFailure] = useState<string | null>(null);
  const [fileKey, setFileKey] = useState(0);

  async function submit(e: React.FormEvent) {
    e.preventDefault();
    setFailure(null);
    const errs = validateUpload({ file, period, tolerance, dateWindowDays: window });
    setErrors(errs);
    if (Object.keys(errs).length > 0 || !file) return;
    try {
      const run = await create.mutateAsync({
        file,
        period,
        sourceKind: "gstr2a",
        tolerance,
        dateWindowDays: window,
      });
      setFile(null);
      setFileKey((k) => k + 1);
      onCreated(run);
    } catch (err) {
      setFailure(reconRefusal(err) ?? "The upload failed. Please try again.");
    }
  }

  return (
    <form
      onSubmit={submit}
      aria-label="Upload portal file"
      noValidate
      className="space-y-3 px-4 py-4"
    >
      <div className="flex flex-wrap items-start gap-4">
        <div className="min-w-[240px] flex-1">
          <label className={LABEL} htmlFor="recon-file">
            Portal file (GSTR-2A Excel)
          </label>
          <input
            key={fileKey}
            id="recon-file"
            name="file"
            type="file"
            accept=".xlsx"
            onChange={(e) => setFile(e.target.files?.[0] ?? null)}
            className="mt-1 block w-full text-[13px]"
          />
          {errors.file && <p role="alert" className={ERR}>{errors.file}</p>}
        </div>
        <div className="w-36">
          <label className={LABEL} htmlFor="recon-tol">Tolerance (₹)</label>
          <Input
            id="recon-tol"
            name="tolerance"
            inputMode="decimal"
            placeholder="1.00"
            value={tolerance}
            onChange={(e) => setTolerance(e.target.value)}
            className="mt-1 h-9"
          />
          {errors.tolerance && <p role="alert" className={ERR}>{errors.tolerance}</p>}
        </div>
        <div className="w-36">
          <label className={LABEL} htmlFor="recon-win">Date window (days)</label>
          <Input
            id="recon-win"
            name="date_window_days"
            inputMode="numeric"
            placeholder="7"
            value={window}
            onChange={(e) => setWindow(e.target.value)}
            className="mt-1 h-9"
          />
          {errors.dateWindowDays && (
            <p role="alert" className={ERR}>{errors.dateWindowDays}</p>
          )}
        </div>
      </div>
      {errors.period && <p role="alert" className={ERR}>{errors.period}</p>}
      <p className="text-[12.5px] text-muted">
        Every upload is a new run; earlier runs stay viewable. Tolerance and
        date window are optional (defaults: ₹1.00 per head, 7 days).
      </p>
      {failure && (
        <p role="alert" data-upload-error className="text-[13px] text-danger-fg">
          {failure}
        </p>
      )}
      <Button type="submit" disabled={create.isPending}>
        <Upload className="size-4" />
        {create.isPending ? "Reconciling…" : "Upload and reconcile"}
      </Button>
    </form>
  );
}
