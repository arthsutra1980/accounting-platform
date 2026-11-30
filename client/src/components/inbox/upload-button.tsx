"use client";

import { useRef } from "react";
import { Loader2, Upload } from "lucide-react";

import { Button } from "@/components/ui/button";
import { useExtract } from "@/lib/invoice-mutations";
import { ACCEPTED_UPLOADS } from "@/lib/upload";

/** Pick files and queue them; `onQueued` gets the first one's document id. */
export function UploadButton({
  disabled,
  onQueued,
}: {
  disabled?: boolean;
  onQueued: (documentId: string) => void;
}) {
  const extract = useExtract();
  const inputRef = useRef<HTMLInputElement>(null);
  return (
    <>
      <input
        ref={inputRef}
        type="file"
        accept={ACCEPTED_UPLOADS}
        multiple
        hidden
        onChange={(e) => {
          const files = Array.from(e.target.files ?? []);
          // so choosing the same file again still fires onChange
          e.target.value = "";
          if (files.length === 0) return;
          extract.mutate(files, {
            onSuccess: ({ documents }) => {
              if (documents[0]) onQueued(documents[0].id);
            },
          });
        }}
      />
      <Button
        disabled={disabled || extract.isPending}
        onClick={() => inputRef.current?.click()}
      >
        {extract.isPending ? (
          <Loader2 className="size-4 animate-spin" />
        ) : (
          <Upload className="size-4" />
        )}
        {extract.isPending ? "Uploading…" : "Upload invoices"}
      </Button>
    </>
  );
}
