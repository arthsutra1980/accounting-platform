# Runbook: viewing an original

`GET /api/v1/documents/{id}/original` (signed-in, tenant-checked) answers with a `url` that works for
5 minutes. What the URL is depends on `STORAGE_BACKEND`; the client needs no setting for either.

| `STORAGE_BACKEND` | `url` | Who serves the bytes | Needs |
|---|---|---|---|
| `r2` | an absolute presigned R2 URL | Cloudflare R2 | a CORS rule on the bucket (GET/HEAD from the app origins) |
| `local` | `/api/v1/originals/<token>` | the API, from `STORAGE_DIR` | a durable volume |

- **Anyone who holds a `url` can read that file until it expires**, with no sign-in. This is true of
  both kinds. Access logs record request paths, so treat fresh log lines as sensitive.
- The local link is signed with `BLOB_URL_SECRET`, or with a key derived from `SESSION_SECRET` when
  that is unset. Setting or changing either one cancels outstanding links.
- A file stored by the other backend answers "Original isn't available in this environment."
  Switching `STORAGE_BACKEND` does not move files.
